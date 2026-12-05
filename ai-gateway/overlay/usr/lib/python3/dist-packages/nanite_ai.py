"""Client for Nanite AI's private, OpenAI-compatible Unix socket."""

import http.client
import json
import os
import socket
from contextlib import closing
from pathlib import Path


class AIError(RuntimeError):
    pass


def socket_path():
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    return runtime / "nanite-ai.sock"


class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout)
        self.path = str(path)

    def connect(self):
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(self.timeout)
            sock.connect(self.path)
        except OSError:
            sock.close()
            raise
        self.sock = sock


class GatewayClient:
    def __init__(self, path=None):
        self.path = path or socket_path()

    def _response(self, connection, method, path, payload=None):
        try:
            connection.request(method, path, body=None if payload is None else json.dumps(payload),
                               headers={"Content-Type": "application/json"})
            response = connection.getresponse()
        except (OSError, http.client.HTTPException) as exc:
            raise AIError("Could not reach the Nanite AI gateway.") from exc
        if response.status >= 400:
            try:
                message = json.loads(response.read(16384))["error"]["message"]
            except (ValueError, KeyError, TypeError, OSError):
                message = f"Nanite AI returned HTTP {response.status}."
            raise AIError(message)
        return response

    def models(self):
        with closing(UnixHTTPConnection(self.path, 8)) as connection:
            response = self._response(connection, "GET", "/v1/models")
            return [model["id"] for model in json.load(response)["data"]]

    def stream(self, model, messages, max_tokens=None):
        payload = {"model": model, "messages": messages, "stream": True}
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        with closing(UnixHTTPConnection(self.path, 620)) as connection:
            response = self._response(connection, "POST", "/v1/chat/completions", payload)
            for line in response:
                if not line.startswith(b"data: "):
                    continue
                body = line[6:].strip()
                if body == b"[DONE]":
                    return
                event = json.loads(body)
                if "error" in event:
                    raise AIError(event["error"]["message"])
                for choice in event.get("choices", ()):
                    if fragment := choice["delta"].get("content"):
                        yield fragment
        raise AIError("The AI response ended early.")
