"""Read-only MCP tools for the explicitly mounted Nanite workspace."""

import hashlib
import json
import os
import select
import stat
import sys
import time
from contextlib import contextmanager

# https://modelcontextprotocol.io/specification/2025-11-25/basic/transports
PROTOCOL_VERSION = "2025-11-25"
WORKSPACE = "/workspace"
MAX_TEXT = 24 * 1024
MAX_DIGEST = 16 * 1024 * 1024
MAX_ENTRIES = 128
MAX_SCANNED = 512
MAX_FRAME = 512 * 1024
MAX_TOOL_CALLS = 16
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


class MCPError(RuntimeError):
    """An MCP operation or workspace read could not complete."""


def _tool(name, description, required=True):
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string", "maxLength": 1024}},
            "required": ["path"] if required else [],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False},
    }


TOOLS = {
    "list_files": _tool("list_files", "List visible files and subdirectories at a workspace path.", False),
    "file_info": _tool("file_info", "Return a workspace file's byte size, modification time and SHA-256 digest."),
    "read_text": _tool("read_text", "Read a workspace file as UTF-8 text, up to 24 KiB."),
}


def _path_for(name, arguments):
    if not isinstance(name, str) or name not in TOOLS:
        raise MCPError("Unknown workspace tool.")
    if not isinstance(arguments, dict) or set(arguments) - {"path"}:
        raise MCPError("The tool accepts a workspace path.")
    path = arguments.get("path", "." if name == "list_files" else None)
    if path == "." and name == "list_files":
        return path, ()
    if not isinstance(path, str) or not path or len(path) > 1024 or not path.isprintable():
        raise MCPError("Use a visible, relative workspace path.")
    parts = tuple(path.split("/"))
    if any(not part or part.startswith(".") for part in parts):
        raise MCPError("Use a visible, relative workspace path.")
    return path, parts


class Workspace:
    def __init__(self, root=WORKSPACE):
        self.root = root

    @contextmanager
    def _directory(self, parts):
        fd = os.open(self.root, DIRECTORY_FLAGS)
        try:
            for part in parts:
                child = os.open(part, DIRECTORY_FLAGS, dir_fd=fd)
                os.close(fd)
                fd = child
            yield fd
        finally:
            os.close(fd)

    @contextmanager
    def _regular_file(self, parts):
        with self._directory(parts[:-1]) as parent:
            fd = os.open(parts[-1], os.O_PATH | os.O_NOFOLLOW, dir_fd=parent)
            try:
                details = os.fstat(fd)
                if not stat.S_ISREG(details.st_mode) or details.st_nlink != 1:
                    raise MCPError("Choose a regular workspace file without links.")
                # Reopen the verified inode so a concurrent rename cannot switch the target.
                with open(f"/proc/self/fd/{fd}", "rb") as source:
                    yield source, details
            finally:
                os.close(fd)

    def _list(self, path, parts):
        result = []
        truncated = False
        with self._directory(parts) as directory, os.scandir(directory) as entries:
            for index, entry in enumerate(entries):
                if index == MAX_SCANNED or len(result) == MAX_ENTRIES:
                    truncated = True
                    break
                if entry.name.startswith(".") or not entry.name.isprintable():
                    continue
                details = entry.stat(follow_symlinks=False)
                if stat.S_ISDIR(details.st_mode):
                    kind = "directory"
                elif stat.S_ISREG(details.st_mode) and details.st_nlink == 1:
                    kind = "file"
                else:
                    continue
                result.append({"name": entry.name, "type": kind})
        return {"path": path, "entries": sorted(result, key=lambda item: item["name"]), "truncated": truncated}

    def call(self, name, arguments):
        path, parts = _path_for(name, arguments)
        try:
            if name == "list_files":
                return self._list(path, parts)
            with self._regular_file(parts) as (source, details):
                if name == "read_text":
                    data = source.read(MAX_TEXT + 1)
                    if len(data) > MAX_TEXT:
                        raise MCPError("The file is larger than the 24 KiB text limit.")
                    try:
                        decoded = data.decode("utf-8")
                    except UnicodeDecodeError:
                        raise MCPError("The file must contain UTF-8 text.") from None
                    if "\0" in decoded:
                        raise MCPError("The file must contain UTF-8 text.")
                    return {"path": path, "text": decoded}
                if details.st_size > MAX_DIGEST:
                    raise MCPError("The file is larger than the 16 MiB digest limit.")
                digest = hashlib.sha256()
                size = 0
                while chunk := source.read(65536):
                    size += len(chunk)
                    if size > MAX_DIGEST:
                        raise MCPError("The file is larger than the 16 MiB digest limit.")
                    digest.update(chunk)
                return {"path": path, "size": size, "modified_ns": details.st_mtime_ns, "sha256": digest.hexdigest()}
        except OSError:
            raise MCPError("The path is unavailable in this workspace.") from None


def _frame(message):
    data = json.dumps(message, ensure_ascii=True, separators=(",", ":")).encode("ascii") + b"\n"
    if len(data) > MAX_FRAME:
        raise MCPError("The MCP message exceeds its size limit.")
    return data


def _ok(request_id, result):
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _tool_result(workspace, params):
    try:
        result = workspace.call(params["name"], params.get("arguments", {}))
    except MCPError as exc:
        return {"content": [{"type": "text", "text": str(exc)}], "isError": True}
    return {
        "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=True)}],
        "structuredContent": result,
        "isError": False,
    }


def serve(reader, writer, workspace=None):
    workspace = Workspace() if workspace is None else workspace
    initializing = ready = False
    calls = 0
    while line := reader.readline(MAX_FRAME + 1):
        if len(line) > MAX_FRAME:
            writer.write(_frame(_error(None, -32700, "Message exceeds its size limit.")))
            writer.flush()
            return
        try:
            request = json.loads(line.decode("utf-8"))
        except (UnicodeError, ValueError, RecursionError):
            writer.write(_frame(_error(None, -32700, "Invalid JSON.")))
            writer.flush()
            continue
        method = request.get("method") if isinstance(request, dict) else None
        if not isinstance(method, str) or request.get("jsonrpc") != "2.0":
            reply = _error(None, -32600, "Invalid request.")
        else:
            if "id" not in request:
                if method == "notifications/initialized" and initializing:
                    ready = True
                continue
            request_id = request["id"]
            params = request.get("params", {})
            if type(request_id) not in (int, str) or (isinstance(request_id, str) and len(request_id) > 256):
                reply = _error(None, -32600, "Invalid request ID.")
            elif not isinstance(params, dict):
                reply = _error(request_id, -32602, "Invalid parameters.")
            elif method == "initialize" and not initializing:
                if (not isinstance(params.get("protocolVersion"), str)
                        or not isinstance(params.get("capabilities"), dict)
                        or not isinstance(params.get("clientInfo"), dict)):
                    reply = _error(request_id, -32602, "Invalid initialization parameters.")
                else:
                    initializing = True
                    reply = _ok(request_id, {
                        "protocolVersion": PROTOCOL_VERSION,
                        "capabilities": {"tools": {"listChanged": False}},
                        "serverInfo": {"name": "nanite-workspace", "version": "1.0"},
                    })
            elif method == "ping":
                reply = _ok(request_id, {})
            elif not ready:
                reply = _error(request_id, -32002, "The MCP session has not initialized.")
            elif method == "tools/list":
                reply = _ok(request_id, {"tools": list(TOOLS.values())})
            elif method == "tools/call":
                if not isinstance(params.get("name"), str) or params["name"] not in TOOLS:
                    reply = _error(request_id, -32602, "Unknown workspace tool.")
                elif calls == MAX_TOOL_CALLS:
                    reply = _error(request_id, -32000, "The workspace session reached its tool call limit.")
                else:
                    calls += 1
                    reply = _ok(request_id, _tool_result(workspace, params))
            else:
                reply = _error(request_id, -32601, "Method not found.")
        writer.write(_frame(reply))
        writer.flush()


class MCPClient:
    """Use a dedicated pair of binary pipes connected to Nanite's sandboxed server."""

    def __init__(self, reader, writer, timeout=10.0):
        self.reader = reader.fileno()
        self.writer = writer.fileno()
        self.timeout = timeout
        self.request_id = 0
        self.buffer = bytearray()
        self.ready = False

    def _send(self, payload, deadline):
        data = memoryview(_frame(payload))
        while data:
            _, writable, _ = select.select([], [self.writer], [], max(0, deadline - time.monotonic()))
            if not writable:
                raise MCPError("The workspace tool timed out.")
            try:
                count = os.write(self.writer, data[:select.PIPE_BUF])
            except OSError:
                raise MCPError("The workspace tool closed its input.") from None
            data = data[count:]

    def _receive(self, deadline):
        while b"\n" not in self.buffer:
            readable, _, _ = select.select([self.reader], [], [], max(0, deadline - time.monotonic()))
            if not readable:
                raise MCPError("The workspace tool timed out.")
            data = os.read(self.reader, min(65536, MAX_FRAME + 1 - len(self.buffer)))
            if not data:
                raise MCPError("The workspace tool closed without a response.")
            self.buffer.extend(data)
            if len(self.buffer) > MAX_FRAME:
                raise MCPError("The MCP response exceeds its size limit.")
        line, _, self.buffer = self.buffer.partition(b"\n")
        try:
            response = json.loads(line.decode("utf-8"))
        except (UnicodeError, ValueError, RecursionError):
            raise MCPError("The workspace tool returned invalid JSON.") from None
        if (not isinstance(response, dict) or response.get("jsonrpc") != "2.0"
                or response.get("id") != self.request_id or not isinstance(response.get("result"), dict)):
            raise MCPError("The workspace tool returned an invalid MCP response.")
        return response["result"]

    def _request(self, method, params):
        self.request_id += 1
        deadline = time.monotonic() + self.timeout
        self._send({"jsonrpc": "2.0", "id": self.request_id, "method": method, "params": params}, deadline)
        return self._receive(deadline)

    def initialize(self):
        response = self._request("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "nanite-local", "version": "1.0"},
        })
        if (response.get("protocolVersion") != PROTOCOL_VERSION
                or response.get("serverInfo") != {"name": "nanite-workspace", "version": "1.0"}):
            raise MCPError("The bundled workspace server returned an unexpected identity or protocol.")
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"},
                   time.monotonic() + self.timeout)
        self.ready = True

    def list_tools(self):
        if not self.ready:
            raise MCPError("The MCP session has not initialized.")
        result = self._request("tools/list", {})
        if result.get("tools") != list(TOOLS.values()):
            raise MCPError("The bundled workspace server returned unexpected tools.")
        return result["tools"]

    def call_tool(self, name, arguments):
        if not self.ready:
            raise MCPError("The MCP session has not initialized.")
        _path_for(name, arguments)
        result = self._request("tools/call", {"name": name, "arguments": arguments})
        if result.get("isError") is True:
            entries = result.get("content")
            if (isinstance(entries, list) and entries and isinstance(entries[0], dict)
                    and isinstance(entries[0].get("text"), str)):
                raise MCPError(entries[0]["text"][:200])
            raise MCPError("The workspace tool could not complete.")
        payload = result.get("structuredContent")
        if not isinstance(payload, dict):
            raise MCPError("The workspace tool returned invalid results.")
        return payload


if __name__ == "__main__":
    if sys.argv[1:] != ["serve"]:
        print("Usage: mcp_local.py serve", file=sys.stderr)
        sys.exit(2)
    serve(sys.stdin.buffer, sys.stdout.buffer)
