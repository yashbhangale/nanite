"""Local commands and opt-in AI requests for Nanite AI Bar."""

import fnmatch
import json
import os
import re
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote_plus, urlsplit
from urllib.request import Request, urlopen

try:
    from nanite_ai import GatewayClient
except ImportError:
    GatewayClient = None


COMMANDS = (
    "Open applications",
    "Open Firefox",
    "Open YouTube",
    "Open files",
    "Open terminal",
    "Find files ",
    "Search web for ",
    "Create a Python project ",
    "Show my RAM usage",
    "Connect to Wi-Fi",
    "Open Bluetooth settings",
    "Change brightness to 80%",
    "Set volume to 50%",
    "Change wallpaper to ",
    "Switch to Simple Mode",
    "Switch to Everything Mode",
    "Ask AI: ",
    "Generate a terminal command to ",
    "Start Ollama",
    "Show AI hardware",
    "Run agent ",
)


def _user_directory(variable, default):
    candidate = Path(os.environ.get(variable, ""))
    return candidate if candidate.is_absolute() else Path.home() / default


def _run(*argv, timeout=25):
    try:
        return subprocess.run(
            argv, capture_output=True, text=True, check=True, timeout=timeout
        ).stdout.strip()
    except FileNotFoundError as exc:
        raise RuntimeError(f"{argv[0]} is unavailable in this session.") from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(exc.stderr.strip() or f"{argv[0]} failed.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"{argv[0]} did not respond.") from exc


def _launch(*argv):
    try:
        subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        raise RuntimeError(f"Could not launch {argv[0]}: {exc.strerror}.") from exc


def _gio():
    from gi.repository import Gio

    return Gio


def _open_uri(uri):
    if not _gio().AppInfo.launch_default_for_uri(uri, None):
        raise RuntimeError("No application could open this item.")


def _open_app(query):
    aliases = {
        "files": "thunar.desktop",
        "file manager": "thunar.desktop",
        "firefox": "firefox-esr.desktop",
        "browser": "firefox-esr.desktop",
        "terminal": "foot.desktop",
    }
    gio = _gio()
    query = query.casefold()
    desktop_id = aliases.get(query)
    if desktop_id:
        application = gio.DesktopAppInfo.new(desktop_id)
    else:
        candidates = [
            app for app in gio.AppInfo.get_all() if app.should_show()
        ]
        matches = [
            app for app in candidates
            if query in (app.get_display_name().casefold(), (app.get_id() or "").casefold())
        ]
        if len(matches) > 1:
            ids = ", ".join(app.get_id() for app in matches if app.get_id())
            raise RuntimeError(f"More than one app matches. Use its desktop ID: {ids}.")
        application = matches[0] if matches else None
    if application is None:
        raise RuntimeError(f"No installed application named {query!r}.")
    if not application.launch([], None):
        raise RuntimeError(f"Could not open {application.get_display_name()}.")
    return f"Opened {application.get_display_name()}."


def _home_path(raw):
    home = Path.home().resolve()
    candidate = Path(raw.strip()).expanduser()
    path = (home / candidate).resolve()
    if not path.is_relative_to(home):
        raise ValueError("Choose a path within your home directory.")
    return path


def _find_files(pattern):
    home = Path.home()
    pattern = f"*{pattern.casefold()}*"
    matches = []
    visited = 0
    for folder, dirs, files in os.walk(home, followlinks=False):
        dirs[:] = sorted(name for name in dirs if not name.startswith("."))
        for name in sorted(name for name in files if not name.startswith(".")):
            if fnmatch.fnmatchcase(name.casefold(), pattern):
                matches.append(str(Path(folder, name).relative_to(home)))
        visited += 1
        if len(matches) >= 20 or visited >= 1500:
            break
    if not matches:
        return "No matching files found."
    return "Files in your home directory:\n" + "\n".join(matches[:20])


def _create_project(name):
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", name):
        raise ValueError("Enter a project name using letters, numbers, dashes, or underscores.")
    folder = _home_path(f"Projects/{name}")
    folder.parent.mkdir(exist_ok=True)
    try:
        folder.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"That project already exists at {folder}.") from exc
    (folder / "pyproject.toml").write_text(
        f'[project]\nname = "{name}"\nversion = "0.1.0"\nrequires-python = ">=3.11"\n',
        encoding="utf-8",
    )
    (folder / "main.py").write_text("", encoding="utf-8")
    return f"Created {folder}."


def _memory_status():
    values = {}
    for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if fields[0] in ("MemTotal:", "MemAvailable:"):
            values[fields[0]] = int(fields[1])
    total = values["MemTotal:"] / 1024**2
    available = values["MemAvailable:"] / 1024**2
    return f"{available:.1f} GiB available of {total:.1f} GiB RAM."


class Ollama:
    def __init__(self, endpoint=None):
        self.endpoint = (endpoint or os.environ.get("NANITE_OLLAMA_URL")
                         or "http://127.0.0.1:11434").rstrip("/")
        url = urlsplit(self.endpoint)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username:
            raise ValueError("NANITE_OLLAMA_URL must be an HTTP(S) URL without embedded credentials.")

    def _request(self, path, payload=None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = Request(self.endpoint + path, data=data, headers={"Content-Type": "application/json"})
        try:
            return urlopen(request, timeout=45 if payload is not None else 3)
        except HTTPError as exc:
            raise RuntimeError(f"Ollama returned HTTP {exc.code}. Check your model and endpoint.") from exc
        except (URLError, TimeoutError) as exc:
            raise RuntimeError("Could not reach Ollama. Start it or configure NANITE_OLLAMA_URL.") from exc

    def models(self):
        with self._request("/api/tags") as response:
            return sorted(model["name"] for model in json.load(response)["models"])

    def stream(self, model, messages):
        with self._request("/api/chat", {
            "model": model,
            "messages": messages,
            "stream": True,
        }) as response:
            for line in response:
                if not line.strip():
                    continue
                event = json.loads(line)
                if event.get("error"):
                    raise RuntimeError(event["error"])
                fragment = event.get("message", {}).get("content")
                if fragment:
                    yield fragment
                if event.get("done"):
                    return
        raise RuntimeError("The AI response ended early.")


class Engine:
    def __init__(self, *, state_dir=None, config_dir=None, ollama=None):
        state = Path(state_dir) if state_dir else _user_directory("XDG_STATE_HOME", ".local/state") / "nanite-bar"
        self.config = Path(config_dir) if config_dir else _user_directory("XDG_CONFIG_HOME", ".config") / "nanite-bar"
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = state / "state.sqlite3"
        with closing(self._connection()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS history (id INTEGER PRIMARY KEY, command TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
        self.uses_gateway = ollama is None and GatewayClient is not None and os.environ.get("NANITE_AI_DIRECT_OLLAMA") != "1"
        self.backend = GatewayClient() if self.uses_gateway else (ollama or Ollama())
        self.conversation = []
        self.conversation_model = ""

    def _connection(self):
        return sqlite3.connect(self.db)

    def history(self):
        with closing(self._connection()) as db:
            return [row[0] for row in db.execute("SELECT command FROM history ORDER BY id DESC LIMIT 100")]

    def _remember(self, text):
        with closing(self._connection()) as db, db:
            db.execute("INSERT INTO history (command) VALUES (?)", (text,))
            db.execute("DELETE FROM history WHERE id NOT IN (SELECT id FROM history ORDER BY id DESC LIMIT 100)")

    def suggest(self, text):
        prefix = text.casefold().lstrip()
        choices = dict.fromkeys((*COMMANDS, *self.history()))
        if prefix.startswith("open ") and len(prefix) > 5:
            for app in _gio().AppInfo.get_all():
                if app.should_show():
                    command = f"Open {app.get_display_name()}"
                    if command.casefold().startswith(prefix):
                        choices.setdefault(command, None)
        return [command for command in choices if command.casefold().startswith(prefix)][:8]

    def models(self):
        return self.backend.models()

    def current_model(self):
        with closing(self._connection()) as db:
            if self.uses_gateway:
                row = db.execute("SELECT value FROM settings WHERE name = 'gateway_model'").fetchone()
                if row:
                    return row[0]
            row = db.execute("SELECT value FROM settings WHERE name = 'model'").fetchone()
        saved_model = row[0] if row else os.environ.get("NANITE_OLLAMA_MODEL", "")
        if self.uses_gateway and saved_model:
            return f"ollama:{saved_model}"
        return saved_model

    def set_model(self, name):
        if not name.strip():
            raise ValueError("Select an installed model.")
        with closing(self._connection()) as db, db:
            db.execute(
                "INSERT INTO settings VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value=excluded.value",
                ("gateway_model" if self.uses_gateway else "model", name),
            )

    def _chat(self, prompt, emit, *, command=False):
        model = self.current_model()
        if not model and self.uses_gateway:
            model = "default"
        elif not model:
            models = self.models()
            if not models:
                raise RuntimeError("No model is installed in Ollama. Install one and select it in the bar.")
            model = models[0]
            self.set_model(model)
        if model != self.conversation_model:
            self.conversation = []
            self.conversation_model = model
        user_message = {"role": "user", "content": prompt}
        if command:
            messages = [{
                "role": "system",
                "content": "Suggest a Linux shell command and explain its effects. "
                           "You are preparing text for human review and cannot execute commands.",
            }, user_message]
        else:
            messages = [*self.conversation, user_message]
        chunks = []
        for fragment in self.backend.stream(model, messages):
            emit(fragment)
            chunks.append(fragment)
        if not command:
            self.conversation = [
                *messages, {"role": "assistant", "content": "".join(chunks)}
            ][-12:]

    def _agent(self, name):
        registry = self.config / "agents.json"
        if not registry.is_file():
            raise RuntimeError("No agents are configured. See the Nanite AI Bar setup guide.")
        agents = json.loads(registry.read_text(encoding="utf-8"))
        argv = agents.get(name)
        if not isinstance(argv, list) or not argv or not all(isinstance(arg, str) and arg for arg in argv):
            raise ValueError(f"No registered agent named {name!r}.")
        _launch(*argv)
        return f"Started {name}."

    def execute(self, text, emit):
        text = text.strip()
        if not text:
            return
        self._remember(text)
        result = self._local_command(text)
        if result is not None:
            emit(result)
            return
        generated = re.fullmatch(r"generate (?:a )?(?:terminal |shell )?command(?: to)? (.+)", text, re.I)
        if generated:
            self._chat(generated[1], emit, command=True)
            return
        prompt = re.sub(r"^ask ai:\s*", "", text, flags=re.I)
        if not prompt:
            raise ValueError("Enter a question to send to Ollama.")
        self._chat(prompt, emit)

    def _local_command(self, text):
        normalized = text.casefold()
        if normalized == "start ollama":
            _run("nanite-runtime", "start", "ollama", timeout=35)
            return "Ollama is running."
        if normalized == "show ai hardware":
            return _run("nanite-hardware")
        if normalized in {"show my ram usage", "show ram usage", "ram usage", "memory usage"}:
            return _memory_status()
        mode = re.fullmatch(r"(?:switch to |enable )?(simple|everything) mode", text, re.I)
        if mode:
            _run("nanite-mode", "set", mode[1].lower())
            return f"Switched to {mode[1].title()} Mode."
        level = re.fullmatch(r"(?:(?:set|change|increase|decrease) )?(brightness|volume)(?: to)? (\d{1,3})%?", text, re.I)
        if level:
            kind, value = level[1].lower(), int(level[2])
            if not 0 <= value <= 100:
                raise ValueError("Enter a percentage from 0 to 100.")
            if kind == "brightness":
                _run("brightnessctl", "--class=backlight", "set", f"{value}%")
            else:
                _run("wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{value}%")
            return f"{kind.title()} set to {value}%."
        for expression, action in (
            (r"find files? (.+)", _find_files),
            (r"create (?:a )?python project (.+)", _create_project),
            (r"run agent (.+)", self._agent),
        ):
            match = re.fullmatch(expression, text, re.I)
            if match:
                return action(match[1].strip())
        wallpaper = re.fullmatch(r"(?:(?:set|change)(?: my)? )?wallpaper to (.+)", text, re.I)
        if wallpaper:
            path = _home_path(wallpaper[1])
            if not path.is_file():
                raise ValueError("Choose an existing image file.")
            _run("nanite-wallpaper", str(path))
            return "Wallpaper updated."
        web = re.fullmatch(r"(?:search web for|search the web for) (.+)", text, re.I)
        if web:
            _open_uri("https://duckduckgo.com/?q=" + quote_plus(web[1]))
            return "Opened search in your browser."
        if normalized in {"connect to wi-fi", "connect to wifi"}:
            _launch("foot", "nmtui", "connect")
            return "Opened available network connections."
        if normalized == "open network settings":
            _launch("nm-connection-editor")
            return "Opened network settings."
        if normalized in {"open bluetooth settings", "bluetooth settings"}:
            _launch("blueman-manager")
            return "Opened Bluetooth settings."
        if normalized in {"open applications", "show applications"}:
            _launch("wofi", "--show", "drun")
            return "Opened the application menu."
        connection = re.fullmatch(r"connect to (?:wi-fi|wifi) (.+)", text, re.I)
        if connection:
            _run("nmcli", "--wait", "15", "connection", "up", "id", connection[1])
            return "Activated the saved network connection."
        opened = re.fullmatch(r"open (.+)", text, re.I)
        if opened:
            target = opened[1].strip()
            if target.casefold() == "youtube":
                _open_uri("https://www.youtube.com/")
                return "Opened YouTube."
            if target.lower().startswith("file "):
                path = _home_path(target[5:])
                if not path.exists():
                    raise ValueError(f"No file or directory found at {path}.")
                _open_uri(path.as_uri())
                return f"Opened {path.name}."
            if target.startswith(("https://", "http://")):
                if not urlsplit(target).hostname:
                    raise ValueError("Enter a valid web address.")
                _open_uri(target)
                return "Opened the website."
            return _open_app(target)
        return None
