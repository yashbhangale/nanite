import hashlib
import io
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
import sys

MODULE_PATH = Path(__file__).resolve().parents[2] / "agents/overlay/usr/lib/nanite-agents"
sys.path.insert(0, str(MODULE_PATH))
from mcp_local import MAX_DIGEST, MAX_TEXT, PROTOCOL_VERSION, MCPClient, MCPError, Workspace, serve


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temporary) / "workspace"
        self.root.mkdir()
        self.workspace = Workspace(self.root)

    def test_tools_restrict_hidden_files_links_special_files_and_traversal(self):
        outside = self.root.parent / "outside.txt"
        outside.write_text("outside", encoding="utf-8")
        (self.root / "link.txt").symlink_to(outside)
        (self.root / "directory-link").symlink_to(self.root.parent, target_is_directory=True)
        os.link(outside, self.root / "hardlink.txt")
        os.mkfifo(self.root / "fifo")
        (self.root / ".env").write_text("hidden", encoding="utf-8")
        (self.root / "visible.txt").write_text("visible", encoding="utf-8")

        expected = [{"name": "visible.txt", "type": "file"}]
        self.assertEqual(self.workspace.call("list_files", {})["entries"], expected)
        for path in ("", "../outside.txt", str(outside), ".env", "link.txt", "hardlink.txt",
                     "fifo", "directory-link/outside.txt", "b//c", "trailing/"):
            with self.subTest(path=path), self.assertRaises(MCPError):
                self.workspace.call("read_text", {"path": path})

    def test_text_and_digest_limits(self):
        (self.root / "readable.txt").write_text("Naníte\n", encoding="utf-8")
        (self.root / "binary.dat").write_bytes(b"not text\xff")
        with (self.root / "large.bin").open("wb") as file:
            file.truncate(MAX_DIGEST + 1)
        (self.root / "long.txt").write_bytes(b"x" * (MAX_TEXT + 1))

        text = self.workspace.call("read_text", {"path": "readable.txt"})
        self.assertEqual(text["text"], "Naníte\n")
        for path in ("binary.dat", "long.txt"):
            with self.subTest(path=path), self.assertRaises(MCPError):
                self.workspace.call("read_text", {"path": path})
        with self.assertRaisesRegex(MCPError, "digest limit"):
            self.workspace.call("file_info", {"path": "large.bin"})

    def test_real_binary_pipes_initialize_list_and_call(self):
        payload = "Curated workspace data.\n".encode()
        (self.root / "sample.txt").write_bytes(payload)
        server_read, client_write = os.pipe()
        client_read, server_write = os.pipe()

        def worker():
            with os.fdopen(server_read, "rb") as reader, os.fdopen(server_write, "wb") as writer:
                serve(reader, writer, self.workspace)

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        with os.fdopen(client_read, "rb") as reader, os.fdopen(client_write, "wb") as writer:
            client = MCPClient(reader, writer, timeout=1)
            client.initialize()
            self.assertEqual({tool["name"] for tool in client.list_tools()},
                             {"list_files", "file_info", "read_text"})
            info = client.call_tool("file_info", {"path": "sample.txt"})
            self.assertEqual(info["size"], len(payload))
            self.assertEqual(info["sha256"], hashlib.sha256(payload).hexdigest())
            self.assertEqual(client.call_tool("read_text", {"path": "sample.txt"})["text"],
                             payload.decode())
            with self.assertRaisesRegex(MCPError, "Unknown"):
                client.call_tool("arbitrary", {})
        thread.join(timeout=1)
        self.assertFalse(thread.is_alive())

    def test_server_requires_initialization_and_rejects_unregistered_tools(self):
        messages = [
            {"id": 1, "method": "tools/list"},
            {"id": 2, "method": "initialize", "params": {
                "protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                "clientInfo": {"name": "test", "version": "1.0"},
            }},
            {"method": "notifications/initialized"},
            {"id": 3, "method": "tools/call", "params": {"name": "arbitrary"}},
            {"id": 4, "method": "tools/list"},
        ]
        reader = io.BytesIO(b"".join((json.dumps({"jsonrpc": "2.0", **message}) + "\n").encode()
                                    for message in messages))
        writer = io.BytesIO()
        serve(reader, writer, self.workspace)
        premature, initialized, rejected, listed = map(json.loads, writer.getvalue().splitlines())
        self.assertEqual(premature["error"]["code"], -32002)
        self.assertEqual(initialized["result"]["protocolVersion"], PROTOCOL_VERSION)
        self.assertEqual(rejected["error"]["code"], -32602)
        self.assertEqual(len(listed["result"]["tools"]), 3)


if __name__ == "__main__":
    unittest.main()
