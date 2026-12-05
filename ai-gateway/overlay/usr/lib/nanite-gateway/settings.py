"""Local gateway settings and credentials."""

import fcntl
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from providers import ProviderError, validate_provider


class GatewayError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def user_directory(variable, fallback):
    path = Path(os.environ.get(variable, ""))
    return path if path.is_absolute() else Path.home() / fallback


def config_directory():
    return user_directory("XDG_CONFIG_HOME", ".config") / "nanite-ai"


def state_directory():
    return user_directory("XDG_STATE_HOME", ".local/state") / "nanite-ai"


def alias_name(value):
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", value):
        raise GatewayError("Use a provider name with lowercase letters, digits, underscores or dashes.")
    return value


def split_model(value):
    if not isinstance(value, str) or ":" not in value:
        raise GatewayError("Use a model ID in provider:model format.")
    alias, model = value.split(":", 1)
    alias_name(alias)
    if not model or len(model) > 300 or any(char.isspace() or not char.isprintable() for char in model):
        raise GatewayError("Enter a model ID of up to 300 printable characters without spaces.")
    return alias, model


def valid_timeout(value):
    if type(value) is not int or not 1 <= value <= 600:
        raise GatewayError("Set a request timeout from 1 to 600 seconds.")
    return value


def validate_settings(settings):
    if not isinstance(settings, dict) or set(settings) != {"providers", "default", "fallback"}:
        raise GatewayError("Invalid Nanite AI configuration.")
    providers = settings["providers"]
    fallback = settings["fallback"]
    if not isinstance(providers, dict) or not isinstance(fallback, list) or len(fallback) > 4:
        raise GatewayError("Configure providers and up to four fallback routes.")
    allowed = {
        "kind", "endpoint", "models", "timeout", "region", "aws_profile", "api_version",
        "api_key_env", "azure_ad_token_env", "input_usd_per_million", "output_usd_per_million",
    }
    for alias, provider in providers.items():
        alias_name(alias)
        if not isinstance(provider, dict) or set(provider) - allowed:
            raise GatewayError(f"Unrecognized setting for provider {alias}.")
        if alias == "ollama" and provider.get("kind") != "ollama":
            raise GatewayError("The built-in ollama alias is reserved for Ollama.")
        for field in ("api_key_env", "azure_ad_token_env"):
            if field in provider and not (
                isinstance(provider[field], str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", provider[field])
            ):
                raise GatewayError(f"Use an environment variable name for {field}.")
        rates = [provider.get(name) for name in ("input_usd_per_million", "output_usd_per_million")]
        if any(rate is not None for rate in rates) and not all(
            type(rate) in (float, int) and 0 <= rate <= 1_000_000 for rate in rates
        ):
            raise GatewayError("Provide both input and output USD rates per million tokens.")
        if "azure_ad_token_env" in provider and provider.get("kind") != "azure":
            raise GatewayError("Azure AD tokens are only supported for Azure OpenAI.")
        valid_timeout(provider.get("timeout", 45))
        models = provider.get("models", [])
        if not isinstance(models, list):
            raise GatewayError(f"Invalid model list for provider {alias}.")
        for model in models:
            if not isinstance(model, str):
                raise GatewayError(f"Invalid model ID for provider {alias}.")
            split_model(f"{alias}:{model}")
        try:
            validate_provider(provider)
        except ProviderError as exc:
            raise GatewayError(str(exc)) from None
    if settings["default"] is not None:
        assert_route(settings, settings["default"])
    for route in fallback:
        assert_route(settings, route)
    if fallback and settings["default"] is None:
        raise GatewayError("Set a default model before configuring fallbacks.")


def assert_route(settings, route):
    alias, model = split_model(route)
    if alias != "ollama" and alias not in settings["providers"]:
        raise GatewayError(f"Unknown provider {alias}.")
    return alias, model


class Settings:
    def __init__(self, directory=None):
        self.directory = Path(directory) if directory is not None else config_directory()
        self.path = self.directory / "providers.json"

    def read(self):
        try:
            with self.path.open(encoding="utf-8") as source:
                settings = json.load(source)
        except FileNotFoundError:
            return {"providers": {}, "default": None, "fallback": []}
        except (UnicodeError, json.JSONDecodeError):
            raise GatewayError("Unable to read providers.json.") from None
        validate_settings(settings)
        return settings

    def update(self, operation):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.directory / ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            settings = self.read()
            operation(settings)
            validate_settings(settings)
            fd, path = tempfile.mkstemp(dir=self.directory, prefix=".providers.")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as output:
                    json.dump(settings, output, indent=2, allow_nan=False)
                    output.write("\n")
                os.replace(path, self.path)
            finally:
                if os.path.exists(path):
                    os.unlink(path)

    @staticmethod
    def provider(settings, alias):
        if alias in settings["providers"]:
            return settings["providers"][alias]
        if alias == "ollama":
            endpoint = os.environ.get("NANITE_OLLAMA_URL") or "http://127.0.0.1:11434"
            provider = {"kind": "ollama", "endpoint": endpoint, "timeout": 120}
            try:
                validate_provider(provider)
            except ProviderError as exc:
                raise GatewayError(str(exc)) from None
            return provider
        raise GatewayError(f"Unknown provider {alias}.", 404)


def secret_tool(operation, alias, field="api_key", value=None):
    arguments = ["secret-tool", operation]
    if operation == "store":
        arguments.extend(["--label", f"Nanite AI {alias} {field}"])
    arguments.extend(["application", "nanite-ai", "provider", alias, "field", field])
    try:
        result = subprocess.run(arguments, input=value, text=True, capture_output=True,
                                timeout=90 if operation == "store" else 8)
    except (OSError, subprocess.TimeoutExpired):
        if operation == "lookup":
            return None
        raise GatewayError("Open and unlock the desktop keyring, then retry.") from None
    if operation == "lookup":
        return result.stdout.rstrip("\n") if result.returncode == 0 else None
    if result.returncode:
        raise GatewayError("The keyring could not update that credential.")


def credentials(alias, provider):
    items = {}
    if provider["kind"] == "bedrock":
        return items
    fields = ["api_key", "azure_ad_token"] if provider["kind"] == "azure" else ["api_key"]
    for field in fields:
        environment = provider.get(f"{field}_env")
        if environment:
            value = os.environ.get(environment)
            if not value:
                raise GatewayError(f"Set {environment} in the gateway session.", 401)
        elif field == "api_key" and provider["kind"] == "ollama" and alias == "ollama":
            value = None
        else:
            value = secret_tool("lookup", alias, field)
        if value:
            items[field] = value
    return items
