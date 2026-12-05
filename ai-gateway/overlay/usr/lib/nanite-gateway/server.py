"""Socket-activated text chat API for Nanite applications."""

import json
import os
import socket
import time
import uuid
from contextlib import closing
from http.server import BaseHTTPRequestHandler
from types import SimpleNamespace

from router import DEFAULT_OUTPUT_TOKENS, Router
from settings import GatewayError

MAX_REQUEST = 1_048_576
MAX_OUTPUT_TOKENS = 8192


def parse_request(body):
    if not isinstance(body, dict):
        raise GatewayError("Send a JSON object with a messages array.")
    supported = {"model", "messages", "stream", "max_tokens", "max_completion_tokens", "stream_options"}
    if set(body) - supported:
        raise GatewayError("Nanite AI supports text chat with model, messages, stream and a token limit.")
    model = body.get("model")
    if model is not None and (not isinstance(model, str) or not model or len(model) > 335):
        raise GatewayError("Specify a valid model ID or omit the model for the default.")
    messages = body.get("messages")
    if not isinstance(messages, list) or not 1 <= len(messages) <= 120:
        raise GatewayError("Send one to 120 text messages.")
    for message in messages:
        if (not isinstance(message, dict) or set(message) != {"role", "content"}
            or message["role"] not in ("system", "user", "assistant")
            or not isinstance(message["content"], str)):
            raise GatewayError("Use text content with a system, user or assistant role.")
    limit = body.get("max_completion_tokens", body.get("max_tokens", DEFAULT_OUTPUT_TOKENS))
    if type(limit) is not int or not 1 <= limit <= MAX_OUTPUT_TOKENS:
        raise GatewayError(f"Set an output token limit between 1 and {MAX_OUTPUT_TOKENS}.")
    streaming = body.get("stream", False)
    stream_options = body.get("stream_options") or {}
    if type(streaming) is not bool or not isinstance(stream_options, dict):
        raise GatewayError("Use a boolean stream value and an optional stream_options object.")
    return model, messages, limit, streaming, stream_options.get("include_usage") is True


def reported_usage(event):
    prompt, completion = event.get("prompt"), event.get("completion")
    if prompt is None or completion is None:
        return None
    return {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion}


class ChatHandler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(20)
        super().setup()

    def log_message(self, *_args):
        return

    def _json(self, payload, status=200):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _error(self, error):
        self._json({"error": {"message": str(error)}}, error.status)

    def do_GET(self):
        try:
            if self.path == "/v1/models":
                models = self.server.router.models()
                self._json({"object": "list", "data": [
                    {"id": model, "object": "model", "owned_by": model.partition(":")[0]} for model in models
                ]})
            elif self.path == "/health":
                self._json({"status": "ok"})
            else:
                self._error(GatewayError("Unknown Nanite AI endpoint.", 404))
        except GatewayError as exc:
            self._error(exc)

    def do_POST(self):
        try:
            if self.path != "/v1/chat/completions":
                raise GatewayError("Unknown Nanite AI endpoint.", 404)
            length = self.headers.get("Content-Length", "")
            if not length.isascii() or not length.isdigit() or len(length) > 8:
                raise GatewayError("Supply a valid Content-Length.")
            if not 1 <= int(length) <= MAX_REQUEST:
                raise GatewayError("The request body is too large or empty.", 413)
            try:
                body = json.loads(self.rfile.read(int(length)))
            except (UnicodeError, ValueError, RecursionError):
                raise GatewayError("Send valid JSON.") from None
            model, messages, limit, streaming, include_usage = parse_request(body)
            with closing(self.server.router.stream(model, messages, limit)) as events:
                if streaming:
                    self._stream(events, include_usage)
                else:
                    self._complete(events)
        except GatewayError as exc:
            self._error(exc)
        except OSError:
            return

    def _metadata(self, streaming):
        return {
            "id": f"chatcmpl-{uuid.uuid4().hex}", "created": int(time.time()),
            "object": "chat.completion.chunk" if streaming else "chat.completion",
        }

    def _event(self, value):
        self.wfile.write(b"data: " + json.dumps(value).encode() + b"\n\n")
        self.wfile.flush()

    def _stream(self, events, include_usage):
        first = next(events, None)
        if first is None:
            raise GatewayError("The model returned no response.", 502)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        message = self._metadata(True)
        message["model"] = first["model"]
        self._event({**message, "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}]})
        try:
            event = first
            while event is not None:
                if text := event.get("text"):
                    self._event({**message, "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}]})
                if event.get("done"):
                    self._event({**message, "choices": [{
                        "index": 0, "delta": {}, "finish_reason": event.get("reason", "stop"),
                    }]})
                    if include_usage and (usage := reported_usage(event)):
                        self._event({**message, "choices": [], "usage": usage})
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                    return
                event = next(events, None)
            raise GatewayError("The response ended early.", 502)
        except GatewayError as exc:
            self._event({"error": {"message": str(exc)}})

    def _complete(self, events):
        fragments = []
        for event in events:
            if text := event.get("text"):
                fragments.append(text)
            if event.get("done"):
                body = {**self._metadata(False), "model": event["model"], "choices": [{
                    "index": 0, "message": {"role": "assistant", "content": "".join(fragments)},
                    "finish_reason": event.get("reason", "stop"),
                }]}
                if usage := reported_usage(event):
                    body["usage"] = usage
                self._json(body)
                return
        raise GatewayError("The response ended early.", 502)


def serve():
    with socket.socket(fileno=os.dup(0)) as connection:
        if connection.family != socket.AF_UNIX or connection.type != socket.SOCK_STREAM:
            raise GatewayError("Start Nanite AI through nanite-ai.socket.")
        ChatHandler(connection, "", SimpleNamespace(router=Router()))
