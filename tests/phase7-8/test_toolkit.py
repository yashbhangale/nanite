import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


LIB = Path(__file__).resolve().parents[2] / "developer-toolkit/overlay/usr/lib/nanite-dev"
sys.path.insert(0, str(LIB))
from nanite_dev import install_local, parser, profile_path, run_profile


class ToolkitTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_profile_install_keeps_last_good_version_on_failure(self):
        def populate(path):
            (path / "ready").touch()

        def fail(path):
            (path / "partial").touch()
            raise RuntimeError("install failed")

        link = install_local(self.root, "vision", "original", populate)
        installed = link.resolve()
        self.assertTrue((installed / "ready").is_file())
        with self.assertRaisesRegex(RuntimeError, "install failed"):
            install_local(self.root, "vision", "updated", fail)
        self.assertEqual(link.resolve(), installed)
        self.assertEqual(list((self.root / "versions").iterdir()), [installed])

    def test_profile_install_does_not_repeat_matching_version(self):
        install_local(self.root, "vision", "same", lambda _path: None)
        with patch("nanite_dev.tempfile.mkdtemp") as allocate:
            install_local(self.root, "vision", "same", lambda _path: None)
        allocate.assert_not_called()

    def test_profile_run_uses_venv_and_drops_external_python_search_paths(self):
        with patch.dict(os.environ, {"PYTHONPATH": "other", "PYTHONHOME": "/external"}):
            with patch("nanite_dev.profile_path", return_value=self.root), patch("nanite_dev.os.execve") as execute:
                run_profile(self.root, "vector", ["python", "work.py"])
        path, arguments, environment = execute.call_args.args
        self.assertEqual(path, self.root / "bin/python")
        self.assertEqual(arguments, ["python", "work.py"])
        self.assertEqual(environment["PYTHONNOUSERSITE"], "1")
        self.assertNotIn("PYTHONHOME", environment)
        self.assertNotIn("PYTHONPATH", environment)

    def test_uninstalled_profile_and_escaping_command_are_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "nanite-dev install llm"):
            profile_path(self.root, "llm")
        with self.assertRaisesRegex(ValueError, "command name"):
            run_profile(self.root, "llm", ["../../bin/python"])

    def test_command_uses_remaining_arguments_verbatim(self):
        command = parser().parse_args(["run", "pytorch", "python", "-c", "print('ok')"])
        self.assertEqual(command.arguments, ["-c", "print('ok')"])


if __name__ == "__main__":
    unittest.main()
