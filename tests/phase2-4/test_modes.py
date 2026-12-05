import os
import subprocess
import tempfile
import unittest
from pathlib import Path

MODE = Path(__file__).resolve().parents[2] / "desktop/modes/usr/bin/nanite-mode"


class DesktopModeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        bin_path = self.path / "bin"
        bin_path.mkdir()
        scripts = {
            "systemctl": """#!/bin/sh
printf '%s\n' "$*" >> "$TEST_ROOT/actions"
case "$2:$3" in
    start:nanite-ai-bar.service) touch "$TEST_ROOT/bar";;
esac
""",
            "busctl": '#!/bin/sh\ntest -e "$TEST_ROOT/bar"\n',
            "nanite-bar": '#!/bin/sh\nprintf "bar %s\\n" "$*" >> "$TEST_ROOT/actions"\n',
        }
        for name, script in scripts.items():
            path = bin_path / name
            path.write_text(script)
            path.chmod(0o755)
        self.env = {**os.environ, "PATH": f"{bin_path}:{os.environ['PATH']}",
                    "XDG_CONFIG_HOME": str(self.path / "config"),
                    "XDG_RUNTIME_DIR": str(self.path / "run"),
                    "XDG_CURRENT_DESKTOP": "sway", "WAYLAND_DISPLAY": "wayland-test",
                    "DISPLAY": "", "SWAYSOCK": "test.sock", "HYPRLAND_INSTANCE_SIGNATURE": "",
                    "TEST_ROOT": str(self.path)}

    def command(self, *args):
        return subprocess.run(
            [MODE, *args], env=self.env, capture_output=True, text=True, check=True, timeout=10
        ).stdout

    def test_preference_outlives_session_and_toggle_changes_components(self):
        self.assertEqual(self.command("status"), "preferred=simple\nruntime=stopped\n")
        self.command("start")
        self.command("toggle")
        self.assertEqual(self.command("status"), "preferred=everything\nruntime=everything\n")
        self.command("stop")
        self.assertEqual(self.command("status"), "preferred=everything\nruntime=stopped\n")
        self.command("start")
        self.assertEqual(self.command("status"), "preferred=everything\nruntime=everything\n")
        self.command("set", "simple")
        self.assertEqual(self.command("status"), "preferred=simple\nruntime=simple\n")
        actions = (self.path / "actions").read_text()
        self.assertIn("bar --idle\n", actions)
        self.assertIn("bar --hide\n", actions)
        self.assertIn("--user start nanite-everything-waybar.service\n", actions)
        self.assertIn("--user import-environment WAYLAND_DISPLAY XDG_CURRENT_DESKTOP SWAYSOCK\n", actions)


if __name__ == "__main__":
    unittest.main()
