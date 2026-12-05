"""Report local hardware and estimate which small Ollama models can fit."""

import argparse
import csv
import json
import os
import platform
import re
import signal
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


GIB = 1024**3
VENDORS = {"0x1002": "AMD", "0x10de": "NVIDIA", "0x8086": "Intel"}
# Estimated working memory for the default quantization and a short context.
MODEL_MEMORY = [
    ("qwen2.5:14b", 13),
    ("qwen2.5:7b", 7),
    ("qwen2.5:3b", 4),
    ("qwen2.5:1.5b", 2.5),
    ("qwen2.5:0.5b", 1.5),
]
PCI_ADDRESS = re.compile(r"([0-9a-f]+):([0-9a-f]{2}:[0-9a-f]{2}\.[0-7])", re.I)
CUDA_CHECK = """
from ctypes import CDLL, byref, c_int, create_string_buffer
from sys import exit
try:
    cuda = CDLL("libcuda.so.1")
    count = c_int()
    if cuda.cuInit(0) == 0 and cuda.cuDeviceGetCount(byref(count)) == 0:
        for ordinal in range(count.value):
            device = c_int()
            bus_id = create_string_buffer(32)
            if cuda.cuDeviceGet(byref(device), ordinal) == 0 and cuda.cuDeviceGetPCIBusId(bus_id, len(bus_id), device) == 0:
                print(bus_id.value.decode("ascii"))
        exit(0)
except (OSError, AttributeError):
    pass
exit(1)
"""


def read_text(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def nonnegative_int(value):
    try:
        number = int(value)
        return number if number >= 0 else None
    except (TypeError, ValueError):
        return None


def memory_info(path):
    result = {"total_bytes": None, "available_bytes": None}
    keys = {"MemTotal": "total_bytes", "MemAvailable": "available_bytes"}
    for key, value in re.findall(r"^(MemTotal|MemAvailable):\s+(\d+)\s+kB", read_text(path), re.M):
        result[keys[key]] = int(value) * 1024
    return result


def pci_address(value):
    if match := PCI_ADDRESS.fullmatch(value):
        return f"{int(match[1], 16):04x}:{match[2].lower()}"
    return None


def discover_gpus(sys_root, dev_root):
    # Read PCI inventory as well as DRM render nodes so a missing kernel driver
    # or a headless compute card does not hide the hardware from the report.
    devices = {
        address.resolve(): []
        for address in (sys_root / "bus/pci/devices").glob("*")
        if read_text(address / "class").startswith("0x03")
    }
    for render in (sys_root / "class/drm").glob("renderD*"):
        device = render / "device"
        if device.exists():
            devices.setdefault(device.resolve(), []).append(render.name)

    gpus = []
    for path, nodes in sorted(devices.items()):
        vendor_id = read_text(path / "vendor")
        total = nonnegative_int(read_text(path / "mem_info_vram_total"))
        used = nonnegative_int(read_text(path / "mem_info_vram_used"))
        gpus.append({
            "vendor": VENDORS.get(vendor_id, "Other"),
            "vendor_id": vendor_id or None,
            "device_id": read_text(path / "device") or None,
            "device": read_text(path / "product_name") or read_text(path / "device") or path.name,
            "pci_address": pci_address(path.name),
            "driver": (path / "driver").resolve().name if (path / "driver").is_symlink() else None,
            "render_nodes": sorted(nodes),
            "device_access": any(os.access(dev_root / "dri" / node, os.R_OK | os.W_OK) for node in nodes),
            "vram_total_bytes": total,
            "vram_free_bytes": max(0, total - used) if total is not None and used is not None else None,
        })
    return gpus


def run_probe(command):
    try:
        process = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True,
            text=True, errors="replace",
            env={**os.environ, "LC_ALL": "C"},
        )
    except FileNotFoundError:
        return "", f"{command[0]} is unavailable"
    except OSError:
        return "", f"{command[0]} could not run"
    try:
        output, _ = process.communicate(timeout=4)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=0.1)
        except subprocess.TimeoutExpired:
            # Drivers can leave a diagnostic in uninterruptible kernel sleep.
            # Return to the caller with the kill pending rather than wait forever.
            pass
        return "", f"{command[0]} timed out"
    finally:
        process.stdout.close()
    if process.returncode:
        return "", f"{command[0]} exited with status {process.returncode}"
    return output, ""


def nvidia_memory(output, gpus):
    by_pci_address = {gpu["pci_address"]: gpu for gpu in gpus if gpu["pci_address"]}
    for row in csv.reader(output.splitlines(), skipinitialspace=True):
        if len(row) != 4:
            continue
        address, name, total, free = row
        gpu = by_pci_address.get(pci_address(address.strip()))
        if gpu is None or gpu["vendor"] != "NVIDIA":
            continue
        gpu["device"] = name.strip()
        for field, value in (("vram_total_bytes", total), ("vram_free_bytes", free)):
            number = nonnegative_int(value)
            if number is not None:
                gpu[field] = number * 1024**2


def vulkan_devices(output):
    devices = []
    for block in re.split(r"^GPU\d+:\s*$", output, flags=re.M)[1:]:
        values = dict(re.findall(r"^\s*(\w+)\s*=\s*(.+)$", block, re.M))
        kind = values.get("deviceType", "")
        if kind in {"PHYSICAL_DEVICE_TYPE_DISCRETE_GPU", "PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU",
                    "PHYSICAL_DEVICE_TYPE_VIRTUAL_GPU"}:
            devices.append({
                "vendor_id": values.get("vendorID"),
                "device": values.get("deviceID"),
                "name": values.get("deviceName", "Vulkan GPU"),
            })
    return devices


def opencl_devices(output):
    vendors = []
    for block in re.split(r"^\s*Device Name\s+[^\n]+$", output, flags=re.M)[1:]:
        if re.search(r"^\s*Device Type\s+.*\bGPU\b", block, re.M):
            match = re.search(r"^\s*Device Vendor\s+([^\n]+)", block, re.M)
            vendors.append(match[1].strip() if match else "Unknown")
    return vendors


def backend(state, detail):
    return {"state": state, "detail": detail}


def recommendations(memory, gpus, cuda_devices, rocm, vulkan):
    available = memory["available_bytes"] or 0
    # Reserve room for the desktop and other apps, then use one GPU at a time.
    ram_budget = available - max(GIB, available // 7)
    gpu_budget = 0
    placement = "cpu"
    for gpu in gpus:
        vram = gpu["vram_free_bytes"]
        if vram is None or vram <= gpu_budget + GIB:
            continue
        if gpu["vendor"] == "NVIDIA" and gpu["pci_address"] in cuda_devices:
            candidate = "cuda"
        elif gpu["vendor"] == "AMD" and rocm:
            candidate = "rocm"
        elif any(device["vendor_id"] == gpu["vendor_id"] and device["device"] == gpu["device_id"] for device in vulkan):
            candidate = "vulkan"
        else:
            continue
        placement = candidate
        gpu_budget = vram - GIB

    choices = []
    for model, memory_gib in MODEL_MEMORY:
        estimate = int(memory_gib * GIB)
        if available >= 2 * GIB and estimate <= gpu_budget:
            target = placement
        elif estimate <= ram_budget:
            target = "cpu"
        else:
            continue
        choices.append({"model": model, "estimated_memory_bytes": estimate, "placement": target})
    return choices


def collect_report(sys_root=Path("/sys"), proc_root=Path("/proc"), dev_root=Path("/dev")):
    memory = memory_info(proc_root / "meminfo")
    gpus = discover_gpus(sys_root, dev_root)
    vendors = {gpu["vendor"] for gpu in gpus}
    commands = {"vulkan": ("vulkaninfo", "--summary"), "opencl": ("clinfo",)}
    nvidia_node = any(re.fullmatch(r"nvidia\d+", node.name) and os.access(node, os.R_OK | os.W_OK)
                      for node in dev_root.glob("nvidia*"))
    if nvidia_node and os.access(dev_root / "nvidiactl", os.R_OK | os.W_OK):
        commands["cuda"] = (sys.executable, "-c", CUDA_CHECK)
    if "AMD" in vendors and os.access(dev_root / "kfd", os.R_OK | os.W_OK):
        commands["rocm"] = ("rocminfo",)
    with ThreadPoolExecutor(max_workers=len(commands)) as workers:
        outputs = dict(zip(commands, workers.map(run_probe, commands.values())))

    vulkan_output, vulkan_error = outputs["vulkan"]
    opencl_output, opencl_error = outputs["opencl"]
    vulkan = vulkan_devices(vulkan_output)
    opencl = opencl_devices(opencl_output)
    cuda_output, cuda_error = outputs.get("cuda", ("", "NVIDIA compute device is absent or inaccessible"))
    cuda_devices = set(filter(None, map(pci_address, cuda_output.splitlines())))
    if cuda_devices:
        nvidia_output, _ = run_probe(
            ("nvidia-smi", "--query-gpu=pci.bus_id,name,memory.total,memory.free", "--format=csv,noheader,nounits")
        )
        nvidia_memory(nvidia_output, gpus)

    backends = {"cpu": backend("available", "Local CPU execution")}
    if cuda_devices:
        backends["cuda"] = backend("available", "CUDA driver initialized and reported visible devices")
    elif "NVIDIA" in vendors:
        backends["cuda"] = backend("detected", cuda_error or "CUDA driver did not report a GPU")
    else:
        backends["cuda"] = backend("unavailable", "No NVIDIA GPU reported")

    rocm_output, rocm_error = outputs.get("rocm", ("", "Compute device /dev/kfd is absent or inaccessible"))
    targets = sorted(set(re.findall(r"^\s*Name:\s*(gfx\w+)\s*$", rocm_output, re.M)))
    if targets:
        backends["rocm"] = backend("available", "ROCm reported GPU targets " + ", ".join(targets))
    elif "AMD" in vendors:
        backends["rocm"] = backend("detected", rocm_error or "rocminfo did not report a GPU agent")
    else:
        backends["rocm"] = backend("unavailable", "No AMD GPU reported")

    if vulkan:
        backends["vulkan"] = backend("available", ", ".join(device["name"] for device in vulkan))
    elif "PHYSICAL_DEVICE_TYPE_CPU" in vulkan_output:
        backends["vulkan"] = backend("software", "Vulkan reported software devices")
    else:
        backends["vulkan"] = backend("unavailable", vulkan_error or "Vulkan did not report a GPU")

    if opencl:
        backends["opencl"] = backend("available", ", ".join(sorted(set(opencl))))
    elif re.search(r"^\s*Device Type\s+.*\bCPU\b", opencl_output, re.M):
        backends["opencl"] = backend("software", "OpenCL reported CPU devices")
    else:
        backends["opencl"] = backend("unavailable", opencl_error or "OpenCL did not report a GPU")

    intel_apis = []
    if any(device["vendor_id"] == "0x8086" for device in vulkan):
        intel_apis.append("Vulkan")
    if any("intel" in vendor.lower() for vendor in opencl):
        intel_apis.append("OpenCL")
    if intel_apis:
        backends["intel"] = backend("available", "Intel GPU exposed through " + " and ".join(intel_apis))
    elif "Intel" in vendors:
        backends["intel"] = backend("detected", "Intel GPU detected. Vulkan or OpenCL acceleration was not verified")
    else:
        backends["intel"] = backend("unavailable", "No Intel GPU reported")

    return {
        "architecture": platform.machine(),
        "memory": memory,
        "gpus": gpus,
        "backends": backends,
        # rocminfo confirms the API, but several AMD cards cannot be ranked
        # from vendor evidence alone.
        "recommendations": recommendations(memory, gpus, cuda_devices,
                                           targets and sum(gpu["vendor"] == "AMD" for gpu in gpus) == 1, vulkan),
    }


def format_gib(size):
    return "unknown" if size is None else f"{size / GIB:.1f} GiB"


def print_report(report):
    print(f"Architecture  {report['architecture']}")
    memory = report["memory"]
    print(f"RAM  {format_gib(memory['total_bytes'])} total, {format_gib(memory['available_bytes'])} available")
    if not report["gpus"]:
        print("No GPU reported by Linux.")
    for gpu in report["gpus"]:
        print(f"GPU  {gpu['vendor']} {gpu['device']} ({gpu['driver'] or 'no kernel driver'})")
        print(f"  VRAM  {format_gib(gpu['vram_total_bytes'])} total, {format_gib(gpu['vram_free_bytes'])} free")
    print("\nCompute backends")
    for name, result in report["backends"].items():
        print(f"  {name:<7} {result['state']:<11} {result['detail']}")
    print("\nSuggested Ollama models for a short context")
    if not report["recommendations"]:
        if memory["available_bytes"] is None:
            print("  Available memory could not be measured.")
        else:
            print("  Available memory is below the smallest model estimate.")
    for choice in report["recommendations"]:
        estimate = format_gib(choice["estimated_memory_bytes"])
        print(f"  {choice['model']:<15} {estimate} estimated on {choice['placement']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit machine-readable hardware information")
    args = parser.parse_args()
    report = collect_report()
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print_report(report)


if __name__ == "__main__":
    main()
