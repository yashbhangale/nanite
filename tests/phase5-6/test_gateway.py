import io
import json
import os
import socketserver
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch


LIB = Path(__file__).resolve().parents[2] / "ai-gateway/overlay/usr/lib"
sys.path[:0] = [str(LIB / "nanite-gateway"), str(LIB / "python3/dist-packages")]
from cli import main
from nanite_ai import AIError, GatewayClient
from router import Router, Usage
from server import ChatHandler
from settings import Settings


MESSAGES = [{"role": "user", "content": "Reply from the test fixture."}]
SECRET = "mock-provider-secret-value"
SECRET_VARIABLE = "NANITE_TEST_PROVIDER_KEY"
EVENTS = [
    {"message": {"content": "hello "}},
    {"message": {"content": "Nanite"}},
    {"done": True, "prompt_eval_count": 11, "eval_count": 4},
]


class OllamaFixture(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        if self.path != "/api/tags":
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"models": [{"name": "tiny:latest"}]}).encode())

    def do_POST(self):
        if self.path != "/api/chat":
            self.send_error(404)
            return
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append((body, self.headers.get("Authorization")))
        self.send_response(self.server.status)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        for event in self.server.events:
            self.wfile.write(json.dumps(event).encode() + b"\n")
            self.wfile.flush()


class GatewayTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix="nanite-gw-")
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.settings = Settings(self.root / "config/nanite-ai")
        self.usage = Usage(self.root / "state/nanite-ai")
        self.env = {
            "XDG_CONFIG_HOME": str(self.root / "config"),
            "XDG_STATE_HOME": str(self.root / "state"),
            "NANITE_OLLAMA_URL": "http://127.0.0.1:11434",
            SECRET_VARIABLE: SECRET,
        }
        self.enterContext(patch.dict(os.environ, self.env))

    def start_server(self, server):
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        return server

    def ollama(self, status=200, events=EVENTS):
        server = ThreadingHTTPServer(("127.0.0.1", 0), OllamaFixture)
        server.events = events
        server.requests = []
        server.status = status
        return self.start_server(server)

    def client(self):
        path = self.root / "ai.sock"
        server = socketserver.UnixStreamServer(str(path), ChatHandler)
        server.router = Router(self.settings, self.usage)
        self.start_server(server)
        return GatewayClient(path)

    def provider(self, server, **extra):
        return {
            "kind": "ollama", "endpoint": f"http://127.0.0.1:{server.server_port}",
            "api_key_env": SECRET_VARIABLE, "timeout": 2, **extra,
        }

    def routes(self, primary, backup):
        self.settings.update(lambda settings: settings.update(
            providers={"primary": self.provider(primary), "backup": self.provider(backup)},
            default="primary:tiny:latest", fallback=["backup:tiny:latest"],
        ))

    def test_automatic_local_and_explicit_routes_stream_and_record_usage(self):
        local = self.ollama()
        self.settings.update(lambda settings: settings["providers"].update({"ollama": self.provider(local)}))
        client = self.client()
        self.assertEqual(client.models(), ["ollama:tiny:latest"])
        self.assertEqual(list(client.stream("default", MESSAGES, max_tokens=12)), ["hello ", "Nanite"])
        self.assertEqual(list(client.stream("ollama:tiny:latest", MESSAGES)), ["hello ", "Nanite"])

        payload, authorization = local.requests[0]
        self.assertEqual(authorization, f"Bearer {SECRET}")
        self.assertTrue(payload["stream"])
        self.assertEqual(payload["model"], "tiny:latest")
        self.assertEqual(payload["messages"], MESSAGES)
        self.assertEqual(payload["options"]["num_predict"], 12)
        self.assertEqual(self.usage.summary(), [{
            "model": "ollama:tiny:latest", "attempts": 2, "successful": 2,
            "input_tokens": 22, "output_tokens": 8, "estimated_usd": 0.0, "unpriced": 0,
        }])
        config = self.settings.path.read_text()
        self.assertIn(SECRET_VARIABLE, config)
        self.assertNotIn(SECRET, config)
        database = self.usage.directory / "usage.sqlite3"
        self.assertNotIn(SECRET.encode(), database.read_bytes())
        self.assertNotIn(MESSAGES[0]["content"].encode(), database.read_bytes())
        self.assertEqual(stat.S_IMODE(database.stat().st_mode), 0o600)

    def test_default_route_retries_before_output_but_explicit_route_does_not(self):
        primary = self.ollama(503, ({"error": SECRET},))
        backup = self.ollama()
        self.routes(primary, backup)
        client = self.client()
        self.assertEqual(list(client.stream("default", MESSAGES)), ["hello ", "Nanite"])
        with self.assertRaisesRegex(AIError, "Ollama rejected") as caught:
            list(client.stream("primary:tiny:latest", MESSAGES))
        self.assertNotIn(SECRET, str(caught.exception))
        self.assertEqual(len(primary.requests), 2)
        self.assertEqual(len(backup.requests), 1)
        by_model = {row["model"]: row for row in self.usage.summary()}
        self.assertEqual(by_model["primary:tiny:latest"]["attempts"], 2)
        self.assertEqual(by_model["primary:tiny:latest"]["successful"], 0)
        self.assertEqual(by_model["backup:tiny:latest"]["successful"], 1)

    def test_authentication_error_prevents_fallback(self):
        primary = self.ollama(401, ({"error": SECRET},))
        backup = self.ollama()
        self.routes(primary, backup)
        with self.assertRaisesRegex(AIError, "Ollama rejected") as caught:
            list(self.client().stream("default", MESSAGES))
        self.assertNotIn(SECRET, str(caught.exception))
        self.assertEqual(len(primary.requests), 1)
        self.assertEqual(backup.requests, [])
        self.assertEqual(self.usage.summary()[0]["successful"], 0)

    def test_partial_output_prevents_fallback_and_surfaces_safe_error(self):
        primary = self.ollama(events=({"message": {"content": "partial"}}, {"error": SECRET}))
        backup = self.ollama()
        self.routes(primary, backup)
        response = self.client().stream("default", MESSAGES)
        self.addCleanup(response.close)
        self.assertEqual(next(response), "partial")
        with self.assertRaisesRegex(AIError, "Ollama could not run this model") as caught:
            next(response)
        self.assertNotIn(SECRET, str(caught.exception))
        self.assertEqual(backup.requests, [])
        self.assertEqual(self.usage.summary()[0]["successful"], 0)

    def test_cost_uses_provider_rates_and_measured_token_counts(self):
        local = self.ollama()
        provider = self.provider(local, input_usd_per_million=2, output_usd_per_million=5)
        self.settings.update(lambda settings: settings["providers"].update({"ollama": provider}))
        list(self.client().stream("ollama:tiny:latest", MESSAGES))
        self.assertAlmostEqual(self.usage.summary()[0]["estimated_usd"], (11 * 2 + 4 * 5) / 1_000_000)

    def cli(self, *arguments):
        environment = {**os.environ, "PYTHONPATH": os.pathsep.join(map(str, (
            LIB / "nanite-gateway", LIB / "python3/dist-packages",
        ))), "PYTHONDONTWRITEBYTECODE": "1"}
        return subprocess.run(
            [sys.executable, "-c", "from cli import main; raise SystemExit(main())", *arguments],
            env=environment, capture_output=True, text=True, timeout=5,
        )

    def test_provider_cli_atomically_preserves_parallel_updates_and_rejects_invalid_replacement(self):
        endpoint = "http://127.0.0.1:12121"
        def add(alias):
            return self.cli("provider", "add", alias, "ollama", "--endpoint", endpoint,
                            "--model", "tiny:latest", "--api-key-env", SECRET_VARIABLE)

        names = ["alpha", "bravo", "charlie", "delta"]
        with ThreadPoolExecutor(max_workers=len(names)) as executor:
            for result in executor.map(add, names):
                self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sorted(self.settings.read()["providers"]), names)
        self.assertEqual(stat.S_IMODE(self.settings.path.stat().st_mode), 0o600)
        previous = self.settings.path.read_bytes()
        invalid = self.cli("provider", "add", "alpha", "ollama", "--endpoint", endpoint, "--timeout", "0")
        self.assertEqual(invalid.returncode, 1)
        self.assertIn("timeout", invalid.stderr)
        self.assertEqual(self.settings.path.read_bytes(), previous)
        self.assertEqual(list(self.settings.directory.glob(".providers.*")), [])
        listed = self.cli("provider", "list")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertEqual(json.loads(listed.stdout)["alpha"]["api_key_env"], SECRET_VARIABLE)
        self.assertNotIn(SECRET, previous.decode() + listed.stdout + listed.stderr)

    def test_cli_sends_key_to_keyring_without_persisting_or_echoing_it(self):
        self.settings.update(lambda settings: settings["providers"].update({"test": {"kind": "openai"}}))
        previous = self.settings.path.read_bytes()
        output, errors = io.StringIO(), io.StringIO()
        with (
            patch.object(sys, "argv", ["nanite-ai", "key", "set", "test", "--stdin"]),
            patch.object(sys, "stdin", io.StringIO(SECRET + "\n")),
            patch("cli.secret_tool") as keyring,
            redirect_stdout(output),
            redirect_stderr(errors),
        ):
            self.assertEqual(main(), 0)
        keyring.assert_called_once_with("store", "test", "api_key", SECRET)
        self.assertEqual(self.settings.path.read_bytes(), previous)
        self.assertNotIn(SECRET, output.getvalue() + errors.getvalue())


if __name__ == "__main__":
    unittest.main()
