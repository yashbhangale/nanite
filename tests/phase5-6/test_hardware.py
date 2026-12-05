import importlib.util
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


SOURCE = Path(__file__).resolve().parents[2] / "ai-runtime/overlay/usr/lib/nanite-runtime/hardware.py"
spec = importlib.util.spec_from_file_location("nanite_hardware", SOURCE)
hardware = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hardware)


class HardwareTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.sys = root / "sys"
        self.proc = root / "proc"
        self.dev = root / "dev"
        self.proc.mkdir()
        self.dev.mkdir()
        (self.proc / "meminfo").write_text("MemTotal: 16777216 kB\nMemAvailable: 3145728 kB\n")

    def gpu(self, address, vendor_id, device_id):
        pci = self.sys / "bus/pci/devices" / address
        pci.mkdir(parents=True)
        (pci / "class").write_text("0x030000")
        (pci / "vendor").write_text(vendor_id)
        (pci / "device").write_text(device_id)
        return pci

    def test_nvidia_without_compute_nodes_skips_driver_calls(self):
        self.gpu("0000:01:00.0", "0x10de", "0x1234")
        (self.dev / "nvidiactl").touch()
        with patch.object(hardware, "run_probe", return_value=("", "Probe unavailable")) as run:
            result = hardware.collect_report(self.sys, self.proc, self.dev)
        tools = {call.args[0][0] for call in run.call_args_list}
        self.assertEqual(tools, {"clinfo", "vulkaninfo"})
        self.assertEqual(result["gpus"][0]["vendor"], "NVIDIA")
        self.assertEqual(result["backends"]["cuda"]["state"], "detected")
        self.assertEqual(result["memory"]["available_bytes"], 3 * hardware.GIB)
        self.assertEqual(result["recommendations"][0]["model"], "qwen2.5:0.5b")

    def test_software_devices_do_not_count_as_gpu_acceleration(self):
        self.gpu("0000:01:00.0", "0x8086", "0x1234")
        outputs = {
            "vulkaninfo": "GPU0:\n deviceType = PHYSICAL_DEVICE_TYPE_CPU\n deviceName = llvmpipe\n",
            "clinfo": "  Device Name     CPU\n  Device Vendor   GenuineIntel\n  Device Type   CPU\n",
        }
        with patch.object(hardware, "run_probe", side_effect=lambda command: (outputs[command[0]], "")):
            report = hardware.collect_report(self.sys, self.proc, self.dev)
        self.assertEqual(report["backends"]["vulkan"]["state"], "software")
        self.assertEqual(report["backends"]["opencl"]["state"], "software")
        self.assertEqual(report["backends"]["intel"]["state"], "detected")

    def test_verified_rocm_gpu_increases_model_capacity(self):
        gpu = self.gpu("0000:01:00.0", "0x1002", "0x1234")
        (gpu / "mem_info_vram_total").write_text(str(12 * hardware.GIB))
        (gpu / "mem_info_vram_used").write_text(str(3 * hardware.GIB))
        (self.dev / "kfd").touch()
        with patch.object(hardware, "run_probe",
                          side_effect=lambda command: ("Name: gfx1100\n", "") if command[0] == "rocminfo" else ("", "")):
            report = hardware.collect_report(self.sys, self.proc, self.dev)
        self.assertEqual(report["backends"]["rocm"]["state"], "available")
        self.assertEqual(report["gpus"][0]["vram_free_bytes"], 9 * hardware.GIB)
        self.assertEqual(report["recommendations"][0]["placement"], "rocm")
        self.assertEqual(report["recommendations"][0]["model"], "qwen2.5:7b")

    def test_nvidia_memory_matches_pci_address(self):
        self.gpu("0000:01:00.0", "0x10de", "0x1234")
        self.gpu("0000:02:00.0", "0x10de", "0x1234")
        devices = hardware.discover_gpus(self.sys, self.dev)
        hardware.nvidia_memory("00000000:02:00.0, Example GPU, 8192, 4096\n", devices)
        self.assertIsNone(devices[0]["vram_total_bytes"])
        self.assertEqual(devices[1]["vram_free_bytes"], 4 * hardware.GIB)

    def test_probe_returns_after_driver_timeout_even_if_process_still_waits(self):
        process = Mock()
        process.communicate.side_effect = subprocess.TimeoutExpired("probe", 4)
        process.wait.side_effect = subprocess.TimeoutExpired("probe", 0.1)
        with patch.object(hardware.subprocess, "Popen", return_value=process), patch.object(hardware.os, "killpg") as kill:
            output, detail = hardware.run_probe(("probe",))
        self.assertEqual((output, detail), ("", "probe timed out"))
        kill.assert_called_once_with(process.pid, signal.SIGKILL)
        process.wait.assert_called_once_with(timeout=0.1)
        process.stdout.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
