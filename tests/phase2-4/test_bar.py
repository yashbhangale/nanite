import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "nanite-bar/overlay/usr/lib/nanite-bar"))
from nanite_core import Engine, Ollama, _create_project, _home_path


class EngineTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.ollama = Mock()
        self.engine = Engine(state_dir=self.root / "state", config_dir=self.root / "config",
                             ollama=self.ollama)
        self.output = []

    def test_local_actions_use_fixed_arguments_without_ai(self):
        with patch("nanite_core._run") as command:
            self.engine.execute("Change brightness to 80%", self.output.append)
            command.assert_called_once_with("brightnessctl", "--class=backlight", "set", "80%")
            self.engine.execute("Enable Everything Mode", self.output.append)
            command.assert_called_with("nanite-mode", "set", "everything")
        self.ollama.models.assert_not_called()
        self.ollama.stream.assert_not_called()
        self.assertEqual(self.engine.history()[0], "Enable Everything Mode")
        self.assertIn("Change brightness to 80%", self.engine.suggest("change br"))

    def test_chat_streams_and_only_chat_reuses_previous_answers(self):
        self.ollama.models.return_value = ["nanite:test"]
        self.ollama.stream.side_effect = [["first ", "answer"], ["second"], ["pwd"]]
        self.engine.execute("Ask AI: First question", self.output.append)
        self.engine.execute("Follow-up", self.output.append)
        self.assertEqual(self.output, ["first ", "answer", "second"])
        self.assertEqual(self.ollama.stream.call_args.args[1][1]["content"], "first answer")
        self.engine.execute("Generate a terminal command to print the directory", self.output.append)
        messages = self.ollama.stream.call_args.args[1]
        self.assertEqual([message["role"] for message in messages], ["system", "user"])
        self.assertNotIn("first answer", str(messages))
        self.assertEqual(self.engine.current_model(), "nanite:test")

    def test_gateway_keeps_a_model_saved_by_an_older_bar(self):
        self.engine.set_model("qwen2.5:0.5b")
        gateway = Mock()
        gateway.stream.return_value = ["hello"]
        with patch("nanite_core.GatewayClient", return_value=gateway), patch.dict(
            "os.environ", {"NANITE_AI_DIRECT_OLLAMA": "0"}
        ):
            engine = Engine(state_dir=self.root / "state", config_dir=self.root / "config")
            self.assertEqual(engine.current_model(), "ollama:qwen2.5:0.5b")
            engine.execute("Ask AI: Hello", self.output.append)
            self.assertEqual(gateway.stream.call_args.args[0], "ollama:qwen2.5:0.5b")
            engine.set_model("default")
            self.assertEqual(engine.current_model(), "default")
        self.assertEqual(self.engine.current_model(), "qwen2.5:0.5b")

    def test_web_and_registered_agent_actions_are_literal(self):
        self.engine.config.mkdir()
        (self.engine.config / "agents.json").write_text(json.dumps({"demo": ["/bin/echo", "one; two"]}))
        with patch("nanite_core._launch") as launch, patch("nanite_core._open_uri") as browser:
            self.engine.execute("Run agent demo", self.output.append)
            launch.assert_called_once_with("/bin/echo", "one; two")
            self.engine.execute("Search web for Trixie & Debian", self.output.append)
            browser.assert_called_once_with("https://duckduckgo.com/?q=Trixie+%26+Debian")
        self.ollama.stream.assert_not_called()

    def test_projects_are_local_and_existing_paths_are_preserved(self):
        with patch("nanite_core.Path.home", return_value=self.root):
            _create_project("example")
            project = self.root / "Projects" / "example"
            self.assertTrue((project / "pyproject.toml").is_file())
            with self.assertRaisesRegex(ValueError, "already exists"):
                _create_project("example")
            with self.assertRaisesRegex(ValueError, "within your home"):
                _home_path("/etc/passwd")
            with self.assertRaises(ValueError):
                _create_project("../example")


class OllamaTests(unittest.TestCase):
    def test_ndjson_stream_over_http(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"models":[{"name":"test:latest"}]}')

            def do_POST(self):
                requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"message":{"content":"hello "}}\n'
                                 b'{"message":{"content":"world"},"done":true}\n')

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                ollama = Ollama(f"http://127.0.0.1:{server.server_port}")
                self.assertEqual(ollama.models(), ["test:latest"])
                self.assertEqual(list(ollama.stream("test:latest", [])), ["hello ", "world"])
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(requests[0], "/api/tags")
        self.assertTrue(requests[1]["stream"])


if __name__ == "__main__":
    unittest.main()
