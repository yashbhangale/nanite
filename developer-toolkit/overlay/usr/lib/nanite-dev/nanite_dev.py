"""Nanite's isolated developer environments and portable tools."""

import argparse
import contextlib
import fcntl
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

IMAGE = Path("/opt/nanite/dev")
SHARE = Path(__file__).resolve().parents[2] / "share/nanite/dev"
PROFILES = ("data", "pytorch", "tensorflow", "llm", "vision", "vector")
ASSETS = {
    "codium": (
        "https://github.com/VSCodium/vscodium/releases/download/1.143.17232/VSCodium-linux-x64-1.143.17232.tar.gz",
        "ca1895aa040bd91a09c709d79eac7862d8c1aa0237fdc25b503deeb8bcd87efd",
    ),
    "uv": (
        "https://files.pythonhosted.org/packages/98/42/8826fee580a06e9f8dff54ea832cd742f802f1d0e8e8472b3326b2b487ef/uv-0.13.13-py3-none-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
        "282acd989aab172885143c209d8ecf3b5cce1d38a8756f243567853039f26dde",
    ),
    "helm": (
        "https://get.helm.sh/helm-v4.3.2-linux-amd64.tar.gz",
        "d1c0278d46beab79582d7e50f5b3dc206944ba8e577cde618513fd07daa53983",
    ),
    "tofu": (
        "https://github.com/opentofu/opentofu/releases/download/v1.13.11/tofu_1.13.11_linux_amd64.tar.gz",
        "a1a6709a90d0e83a8ad8108df9a1aeec7e9d33127670e5a4ccbe244125a79e44",
    ),
}
TOOLS = {"helm": "linux-amd64/helm", "tofu": "tofu"}


def data_location():
    configured = Path(os.environ.get("XDG_DATA_HOME", ""))
    return (configured if configured.is_absolute() else Path.home() / ".local/share") / "nanite/dev"


@contextlib.contextmanager
def file_lock(root, name):
    locks = root / "locks"
    locks.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (locks / name).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def download(name, destination):
    url, expected = ASSETS[name]
    with urllib.request.urlopen(url, timeout=90) as source, destination.open("wb") as output:
        if not source.geturl().startswith("https://"):
            raise RuntimeError(f"{name} download redirected outside HTTPS.")
        shutil.copyfileobj(source, output)
    with destination.open("rb") as source:
        actual = hashlib.file_digest(source, "sha256").hexdigest()
    if actual != expected:
        raise RuntimeError(f"SHA-256 verification failed for {name}.")


def copy_executable(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("wb") as output:
        shutil.copyfileobj(source, output)
    target.chmod(0o755)


def unpack_uv(archive, bin_dir):
    with zipfile.ZipFile(archive) as package:
        for name in ("uv", "uvx"):
            member, = (path for path in package.namelist() if path.endswith(f".data/scripts/{name}"))
            with package.open(member) as data:
                copy_executable(data, bin_dir / name)


def uv_environment():
    return {
        key: value for key, value in os.environ.items()
        if not key.startswith(("UV_", "PIP_")) and key not in {"PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"}
    }


def profile_requirements(profile):
    return SHARE / "profiles" / f"{profile}.txt"


def install_environment(path, profile, uv, *, no_cache=False):
    env = uv_environment()
    command = [str(uv), "--no-config"]
    if no_cache:
        command.append("--no-cache")
    subprocess.run(
        [*command, "venv", "--python", "/usr/bin/python3", "--no-python-downloads", str(path)],
        check=True, env=env,
    )
    args = [
        *command, "pip", "sync", "--python", str(path / "bin/python"),
        "--default-index", "https://pypi.org/simple", "--only-binary", ":all:", "--require-hashes",
    ]
    if profile == "pytorch":
        args.extend(("--torch-backend", "cpu"))
    subprocess.run([*args, str(profile_requirements(profile))], check=True, env=env)


def provision():
    """Image builder entry point. The desktop uses these read-only assets."""
    IMAGE.mkdir(parents=True, exist_ok=True, mode=0o755)
    with tempfile.TemporaryDirectory() as temporary:
        archive = Path(temporary) / "download"
        download("uv", archive)
        unpack_uv(archive, IMAGE / "bin")
        download("codium", archive)
        editor = IMAGE / "codium"
        editor.mkdir(exist_ok=True)
        with tarfile.open(archive, "r:gz") as bundle:
            bundle.extractall(editor, filter="data")
        if not (editor / "bin/codium").is_file():
            raise RuntimeError("VSCodium archive is missing the launcher.")
    install_environment(IMAGE / "data", "data", IMAGE / "bin/uv", no_cache=True)


def install_local(root, name, digest, populate):
    with file_lock(root, name):
        entry = root / "installed" / name
        entry.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        signature = entry / ".nanite-build"
        if signature.is_file() and signature.read_text() == digest:
            return entry
        versions = root / "versions"
        versions.mkdir(exist_ok=True, mode=0o700)
        target = Path(tempfile.mkdtemp(prefix=f"{name}-", dir=versions))
        pending = entry.with_name(f".{target.name}")
        try:
            populate(target)
            (target / ".nanite-build").write_text(digest)
            pending.symlink_to(target)
            pending.replace(entry)
        finally:
            if pending.is_symlink():
                pending.unlink()
            if not entry.is_symlink() or entry.resolve() != target:
                shutil.rmtree(target)
        return entry


def install_profile(root, name):
    if name == "data":
        return profile_path(root, name)
    digest = hashlib.sha256(profile_requirements(name).read_bytes()).hexdigest()
    return install_local(root, name, digest, lambda path: install_environment(path, name, IMAGE / "bin/uv"))


def install_tool(root, name):
    def extract(path):
        with tempfile.TemporaryDirectory(dir=path) as temporary:
            archive = Path(temporary) / "tool.tar.gz"
            download(name, archive)
            with tarfile.open(archive, "r:gz") as bundle:
                member = bundle.getmember(TOOLS[name])
                if not member.isfile():
                    raise RuntimeError(f"{name} archive has an invalid executable.")
                with bundle.extractfile(member) as source:
                    copy_executable(source, path / "bin" / name)
    return install_local(root, name, ASSETS[name][1], extract)


def profile_path(root, name):
    path = IMAGE / "data" if name == "data" else root / "installed" / name
    if not (path / "bin/python").is_file():
        operation = "rebuild the desktop image" if name == "data" else f"run nanite-dev install {name}"
        raise RuntimeError(f"Profile {name} is unavailable. Please {operation}.")
    return path


def run_profile(root, name, arguments):
    command, *args = arguments
    if not command or Path(command).name != command or command in {".", ".."}:
        raise ValueError("Choose a command name from the selected environment.")
    env = os.environ.copy()
    for key in ("PYTHONPATH", "PYTHONHOME"):
        env.pop(key, None)
    profile = profile_path(root, name)
    bin_dir = profile / "bin"
    env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", os.defpath)
    env["PYTHONNOUSERSITE"] = "1"
    env["VIRTUAL_ENV"] = str(profile)
    os.execve(bin_dir / command, [command, *args], env)


def port_number(value):
    value = int(value)
    if not 1024 <= value <= 65535:
        raise argparse.ArgumentTypeError("Enter a port from 1024 to 65535.")
    return value


def parser():
    command = argparse.ArgumentParser(prog="nanite-dev", description=__doc__)
    actions = command.add_subparsers(dest="action", required=True)
    actions.add_parser("status", help="List developer profiles and portable tools")
    setup = actions.add_parser("install", help="Install a user-local Python profile")
    setup.add_argument("profile", choices=PROFILES)
    run = actions.add_parser("run", help="Run a command from an isolated profile")
    run.add_argument("profile", choices=PROFILES)
    run.add_argument("command")
    run.add_argument("arguments", nargs=argparse.REMAINDER)
    notebook = actions.add_parser("jupyter", help="Serve JupyterLab on localhost")
    notebook.add_argument("--port", type=port_number, default=8888)
    notebook.add_argument("--directory", type=Path, default=Path.cwd())
    kernel = actions.add_parser("kernel", help="Register an installed profile as a Jupyter kernel")
    kernel.add_argument("profile", choices=PROFILES[1:])
    tool = actions.add_parser("tool", help="Install or run Helm and OpenTofu")
    tool_actions = tool.add_subparsers(dest="tool_action", required=True)
    for verb in ("install", "run"):
        handler = tool_actions.add_parser(verb)
        handler.add_argument("name", choices=TOOLS)
        if verb == "run":
            handler.add_argument("arguments", nargs=argparse.REMAINDER)
    return command


def main():
    args = parser().parse_args()
    root = data_location()
    try:
        if args.action == "status":
            for name in PROFILES:
                try:
                    location = profile_path(root, name)
                except RuntimeError:
                    location = "not installed"
                print(f"{name}: {location}")
            for name in TOOLS:
                path = root / "installed" / name / "bin" / name
                print(f"{name}: {path if path.is_file() else 'not installed'}")
        elif args.action == "install":
            print(f"{args.profile}: {install_profile(root, args.profile)}")
        elif args.action == "run":
            run_profile(root, args.profile, [args.command, *args.arguments])
        elif args.action == "jupyter":
            if os.geteuid() == 0:
                raise RuntimeError("Start JupyterLab as a regular desktop user.")
            directory = args.directory.resolve(strict=True)
            if not directory.is_dir():
                raise RuntimeError("Choose a directory for JupyterLab.")
            run_profile(root, "data", [
                "jupyter-lab", "--ip=127.0.0.1", "--no-browser",
                f"--port={args.port}", f"--ServerApp.root_dir={directory}",
            ])
        elif args.action == "kernel":
            run_profile(root, args.profile, [
                "python", "-m", "ipykernel", "install", "--user",
                "--name", f"nanite-{args.profile}", "--display-name", f"Nanite {args.profile}",
            ])
        elif args.tool_action == "install":
            print(f"{args.name}: {install_tool(root, args.name)}")
        else:
            program = root / "installed" / args.name / "bin" / args.name
            if not program.is_file():
                raise RuntimeError(f"Run nanite-dev tool install {args.name} first.")
            os.execv(program, [args.name, *args.arguments])
    except (RuntimeError, OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"nanite-dev: {error}", file=sys.stderr)
        return 1
    return 0
