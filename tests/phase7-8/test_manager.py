import contextlib
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import patch


AGENTS = Path(__file__).resolve().parents[2] / "agents/overlay/usr/lib/nanite-agents"
sys.path.insert(0, str(AGENTS))
import manager


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.workspace = self.root / "project"
        self.workspace.mkdir()
        self.config = self.root / "config"
        self.state = self.root / "state"
        self.enterContext(patch.dict(os.environ, {
            "XDG_CONFIG_HOME": str(self.config), "XDG_STATE_HOME": str(self.state),
        }))

    def audit(self):
        path = self.state / "nanite-agents/audit.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()]

    def test_install_configure_and_audit(self):
        with self.assertRaisesRegex(manager.AgentError, "Install the workspace agent"):
            manager.configure(self.workspace, None, False)
        manager.configure(self.workspace, None, True)
        manager.configure(None, "local:model", False)
        self.assertEqual(manager.read_profile(), {
            "workspace": str(self.workspace), "gateway_model": "local:model",
        })
        self.assertEqual([entry["event"] for entry in self.audit()], ["install", "configure"])
        profile = self.config / "nanite-agents/workspace.json"
        self.assertEqual(stat.S_IMODE(profile.stat().st_mode), 0o600)
        with self.assertRaises(manager.AgentError):
            manager.configure(None, "bad model", False)
        self.assertEqual(manager.read_profile()["gateway_model"], "local:model")

    def test_summary_requires_approved_configured_route_before_mcp(self):
        manager.configure(self.workspace, "local:model", True)
        with patch.object(manager, "mcp_request") as mcp, patch.object(manager, "summarize") as summary:
            with self.assertRaisesRegex(manager.AgentError, "explicitly approve"):
                manager.workflow("summary", "doc.txt")
            manager.configure(None, "", False)
            with self.assertRaisesRegex(manager.AgentError, "gateway model"):
                manager.workflow("summary", "doc.txt", approve=True)
            mcp.assert_not_called()
            summary.assert_not_called()
        self.assertEqual([entry["event"] for entry in self.audit()].count("denied"), 2)

    def test_fixed_offline_readonly_sandbox(self):
        workspace = self.root / "workspace with ; shell characters"
        argv = manager.sandbox_command(workspace)
        self.assertEqual(argv[0], "/usr/bin/bwrap")
        for argument in ("--unshare-all", "--unshare-user", "--disable-userns", "--clearenv"):
            self.assertIn(argument, argv)
        self.assertEqual(argv[argv.index("--cap-drop") + 1], "ALL")
        self.assertIn(("--ro-bind", str(workspace), "/workspace"), zip(argv, argv[1:], argv[2:]))
        self.assertNotIn("--share-net", argv)
        self.assertNotIn("--bind", argv)
        self.assertEqual(argv[-5:], ["--", "/usr/bin/python3", "-I",
                                    "/usr/lib/nanite-agents/mcp_local.py", "serve"])

    def test_missing_sandbox_fails_without_retries_or_network(self):
        manager.configure(self.workspace, "local:model", True)
        module = ModuleType("mcp_local")
        module.MCPClient = object
        with patch.dict(sys.modules, {"mcp_local": module}), \
                patch.object(manager.subprocess, "Popen", side_effect=FileNotFoundError) as launch, \
                patch.object(manager, "summarize") as summary:
            with self.assertRaises(FileNotFoundError):
                manager.workflow("summary", "doc.txt", approve=True)
            launch.assert_called_once()
            self.assertEqual(launch.call_args.args[0], manager.sandbox_command(self.workspace))
            summary.assert_not_called()
        self.assertEqual([entry["event"] for entry in self.audit()], ["install", "started", "failed"])

    def test_success_records_results_without_relocking_a_held_directory(self):
        real_lock = manager.lock
        held = set()

        @contextlib.contextmanager
        def checked_lock(directory):
            self.assertNotIn(directory, held)
            held.add(directory)
            try:
                with real_lock(directory):
                    yield
            finally:
                held.remove(directory)

        with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.state)}), \
                patch.object(manager, "lock", checked_lock), \
                patch.object(manager, "mcp_request", return_value={"files": ["doc.txt"]}), \
                contextlib.redirect_stdout(io.StringIO()):
            manager.configure(self.workspace, None, True)
            manager.workflow("inventory", ".")
        self.assertEqual([entry["event"] for entry in self.audit()], ["install", "started", "finished"])
        self.assertEqual(json.loads((self.state / "nanite-agents/last.log").read_text()),
                         {"files": ["doc.txt"]})

    def test_root_rejected_before_execution(self):
        stderr = io.StringIO()
        with patch.object(sys, "argv", ["nanite-agent", "run", "inventory"]), \
                patch.object(manager.os, "geteuid", return_value=0), \
                patch.object(manager, "workflow") as workflow, contextlib.redirect_stderr(stderr):
            self.assertEqual(manager.main(), 1)
        workflow.assert_not_called()
        self.assertIn("desktop user", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
