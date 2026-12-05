"""Model routing, local inference and usage accounting."""

import json
import os
import selectors
import sqlite3
import subprocess
import time
from contextlib import closing
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from providers import ProviderError, completion_options, discover_models
from settings import GatewayError, Settings, assert_route, credentials, state_directory

DEFAULT_OUTPUT_TOKENS = 1024
RETRYABLE = {408, 429, 500, 502, 503, 504}
MANAGED_OLLAMA = "http://127.0.0.1:11434"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def native_ollama(endpoint, secret, model, messages, max_tokens, timeout):
    opener = build_opener(NoRedirect(), ProxyHandler({}))
    headers = {"Content-Type": "application/json"}
    if key := secret.get("api_key"):
        headers["Authorization"] = f"Bearer {key}"
    request = Request(endpoint.rstrip("/") + "/api/chat", headers=headers, data=json.dumps({
        "model": model, "messages": messages, "stream": True, "keep_alive": "2m",
        "options": {"num_predict": max_tokens},
    }).encode())
    deadline = time.monotonic() + timeout
    try:
        with opener.open(request, timeout=timeout) as reply:
            for line in reply:
                if time.monotonic() >= deadline:
                    raise GatewayError("Ollama exceeded the request timeout.", 504)
                if not line.strip():
                    continue
                event = json.loads(line)
                if event.get("error"):
                    raise GatewayError("Ollama could not run this model.", 502)
                if text := event.get("message", {}).get("content"):
                    yield {"text": text}
                if event.get("done"):
                    yield {
                        "done": True, "prompt": event.get("prompt_eval_count"),
                        "completion": event.get("eval_count"), "usd": 0.0,
                        "reason": event.get("done_reason", "stop"),
                    }
                    return
    except HTTPError as exc:
        if exc.code == 404:
            raise GatewayError("Ollama does not have this model. Download it explicitly with nanite-runtime pull.", 404) from None
        raise GatewayError("Ollama rejected the request.", exc.code) from None
    except (URLError, OSError):
        raise GatewayError("Ollama is unavailable. Use nanite-runtime start ollama.", 503) from None
    except (ValueError, TypeError, AttributeError):
        raise GatewayError("Ollama sent an invalid response.", 502) from None
    raise GatewayError("Ollama closed the response early.", 502)


def worker_events(payload, timeout):
    script = Path(__file__).with_name("litellm_worker.py")
    try:
        process = subprocess.Popen(
            ["nanite-runtime", "run", "litellm", "-u", str(script)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
    except OSError:
        raise GatewayError("Install LiteLLM with nanite-runtime install litellm.", 503) from None
    deadline = time.monotonic() + timeout
    try:
        try:
            process.stdin.write(json.dumps(payload).encode())
            process.stdin.close()
        except (BrokenPipeError, OSError):
            raise GatewayError("Install LiteLLM with nanite-runtime install litellm.", 503) from None
        buffer = b""
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while time.monotonic() < deadline:
                if not selector.select(max(0, deadline - time.monotonic())):
                    break
                data = os.read(process.stdout.fileno(), 65536)
                if not data:
                    raise GatewayError("LiteLLM did not finish. Check nanite-runtime status litellm.", 502)
                lines = (buffer + data).split(b"\n")
                buffer = lines.pop()
                if len(buffer) > 2_000_000:
                    raise GatewayError("LiteLLM sent an invalid response.", 502)
                for line in lines:
                    try:
                        event = json.loads(line)
                    except ValueError:
                        raise GatewayError("LiteLLM sent an invalid response.", 502) from None
                    if "error" in event:
                        raise GatewayError(event["error"], event["status"])
                    yield event
                    if event.get("done"):
                        return
        raise GatewayError("The provider exceeded the request timeout.", 504)
    finally:
        process.stdin.close()
        process.stdout.close()
        if process.poll() is None:
            process.kill()
        process.wait()


def start_local_ollama():
    try:
        subprocess.run(
            ["nanite-runtime", "start", "ollama"], check=True, timeout=35,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        raise GatewayError(
            "Ollama could not start. Use nanite-runtime install ollama or check nanite-runtime status ollama.", 503
        ) from None


class Usage:
    def __init__(self, directory=None):
        self.directory = Path(directory) if directory is not None else state_directory()

    def _connect(self):
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = self.directory / "usage.sqlite3"
        fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        os.close(fd)
        conn = sqlite3.connect(path)
        conn.execute("""CREATE TABLE IF NOT EXISTS requests (
            epoch INTEGER, model TEXT, status INTEGER, input_tokens INTEGER,
            output_tokens INTEGER, estimated_usd REAL
        )""")
        return conn

    def record(self, model, status, result):
        with closing(self._connect()) as db, db:
            db.execute("INSERT INTO requests VALUES (?, ?, ?, ?, ?, ?)", (
                int(time.time()), model, status, result.get("prompt"),
                result.get("completion"), result.get("usd"),
            ))

    def summary(self):
        with closing(self._connect()) as db:
            cursor = db.execute("""SELECT model, COUNT(*) AS attempts,
                COUNT(CASE WHEN status = 200 THEN 1 END) AS successful,
                SUM(input_tokens) AS input_tokens, SUM(output_tokens) AS output_tokens,
                SUM(estimated_usd) AS estimated_usd,
                COUNT(CASE WHEN status = 200 AND estimated_usd IS NULL THEN 1 END) AS unpriced
                FROM requests GROUP BY model ORDER BY model""")
            return [dict(zip((column[0] for column in cursor.description), row)) for row in cursor]


class Router:
    def __init__(self, settings=None, usage=None):
        self.settings = settings or Settings()
        self.usage = usage or Usage()

    def discover(self, alias, provider=None, timeout=None):
        provider = provider or self.settings.provider(self.settings.read(), alias)
        timeout = timeout or min(provider.get("timeout", 45), 30)
        secret = credentials(alias, provider)
        if provider["kind"] == "bedrock":
            with closing(worker_events({"action": "discover", "provider": provider,
                                        "credentials": secret, "timeout": timeout}, timeout)) as events:
                return next(events)["models"]
        try:
            return discover_models(provider, secret, timeout)
        except ProviderError as exc:
            raise GatewayError(str(exc), getattr(exc, "status", None) or 502) from None

    def models(self):
        settings = self.settings.read()
        items = ["default"] if settings["default"] else []
        for alias, provider in settings["providers"].items():
            items.extend(f"{alias}:{model}" for model in provider.get("models", []))
        try:
            provider = self.settings.provider(settings, "ollama")
            items.extend(f"ollama:{model}" for model in (self.discover("ollama", provider, timeout=2) or []))
        except GatewayError:
            pass
        return list(dict.fromkeys(items))

    def _routes(self, settings, model):
        if model and model != "default":
            return [model]
        if settings["default"]:
            return list(dict.fromkeys([settings["default"], *settings["fallback"]]))
        provider = self.settings.provider(settings, "ollama")
        if provider.get("endpoint") == MANAGED_OLLAMA:
            start_local_ollama()
        local = self.discover("ollama", provider, timeout=3) or provider.get("models", [])
        if local:
            return [f"ollama:{local[0]}"]
        raise GatewayError("No local model is ready. Start Ollama and request a model download, or choose a default provider.", 503)

    def _request(self, alias, provider, native, messages, max_tokens):
        secret = credentials(alias, provider)
        timeout = provider.get("timeout", 45)
        if provider["kind"] == "ollama":
            try:
                options = completion_options(provider, native, secret)
            except ProviderError as exc:
                raise GatewayError(str(exc), getattr(exc, "status", None) or 400) from None
            if options["api_base"] == MANAGED_OLLAMA:
                start_local_ollama()
            return native_ollama(options["api_base"], secret, native, messages, max_tokens, timeout)
        try:
            options = completion_options(provider, native, secret)
        except ProviderError as exc:
            raise GatewayError(str(exc), getattr(exc, "status", None) or 400) from None
        return worker_events({
            "action": "chat", "options": options, "messages": messages, "max_tokens": max_tokens,
            "timeout": timeout, "kind": provider["kind"],
        }, timeout)

    def stream(self, model, messages, max_tokens=DEFAULT_OUTPUT_TOKENS):
        settings = self.settings.read()
        routes = self._routes(settings, model)
        for index, selected in enumerate(routes):
            alias, native = assert_route(settings, selected)
            provider = self.settings.provider(settings, alias)
            emitted = False
            try:
                with closing(self._request(alias, provider, native, messages, max_tokens)) as response:
                    for event in response:
                        event["model"] = selected
                        if event.get("done"):
                            if "input_usd_per_million" in provider and event.get("prompt") is not None and event.get("completion") is not None:
                                event["usd"] = (
                                    event["prompt"] * provider["input_usd_per_million"]
                                    + event["completion"] * provider["output_usd_per_million"]
                                ) / 1_000_000
                            self.usage.record(selected, 200, event)
                        emitted = emitted or bool(event.get("text"))
                        yield event
            except GatewayError as exc:
                self.usage.record(selected, exc.status, {})
                if emitted or exc.status not in RETRYABLE or index + 1 == len(routes):
                    raise
            else:
                return
