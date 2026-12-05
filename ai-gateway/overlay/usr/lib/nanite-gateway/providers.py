"""Provider-specific options and model discovery for Nanite's LiteLLM gateway."""

import ipaddress
import json
import re
import time
from contextlib import closing
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


@dataclass(frozen=True)
class ProviderSpec:
    prefix: str
    api_base: str | None
    models_path: str | None = "/models"
    auth: str = "bearer"


SPECS = {
    "openai": ProviderSpec("openai", "https://api.openai.com/v1"),
    "anthropic": ProviderSpec("anthropic", "https://api.anthropic.com", "/v1/models", "anthropic"),
    "gemini": ProviderSpec("gemini", "https://generativelanguage.googleapis.com", auth="gemini"),
    "openrouter": ProviderSpec("openrouter", "https://openrouter.ai/api/v1"),
    "bedrock": ProviderSpec("bedrock", None, None, "aws"),
    "azure": ProviderSpec("azure", None, None, "azure"),
    "huggingface": ProviderSpec("openai", "https://router.huggingface.co/v1"),
    "mistral": ProviderSpec("mistral", "https://api.mistral.ai/v1"),
    "groq": ProviderSpec("groq", "https://api.groq.com/openai/v1"),
    "deepseek": ProviderSpec("deepseek", "https://api.deepseek.com"),
    "ollama": ProviderSpec("ollama_chat", "http://127.0.0.1:11434", "/api/tags", "optional"),
    "custom": ProviderSpec("openai", None, auth="optional"),
}
AZURE_API_VERSION = "2024-10-21"
ANTHROPIC_VERSION = "2023-06-01"
MAX_DISCOVERY_BYTES = 8 * 1024 * 1024
MAX_DISCOVERY_PAGES = 16
MODEL_ID = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./:@+~\-]{0,511}\Z")


class ProviderError(RuntimeError):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = self.status_code = status


def provider_spec(kind):
    try:
        return SPECS[kind]
    except (KeyError, TypeError):
        raise ProviderError("Unsupported provider kind.") from None


def requires_api_key(kind):
    return provider_spec(kind).auth in {"bearer", "anthropic", "gemini"}


def _loopback(hostname):
    if hostname == "localhost":
        return True
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def _valid_base(endpoint, kind):
    if not isinstance(endpoint, str) or any(
        char.isspace() or ord(char) < 32 or char in "\\?#" for char in endpoint
    ):
        raise ProviderError("Provider endpoint must be an absolute URL without whitespace, a query or a fragment.")
    try:
        url = urlsplit(endpoint)
        port = url.port
    except ValueError:
        raise ProviderError("Provider endpoint has an invalid host or port.") from None
    if not url.hostname or url.username is not None or port == 0:
        raise ProviderError("Provider endpoint must have a host and omit embedded credentials.")
    if url.scheme != "https" and not (
        url.scheme == "http" and kind in {"custom", "ollama"} and _loopback(url.hostname)
    ):
        raise ProviderError("Use HTTPS for provider endpoints. Local Ollama and custom loopback endpoints may use HTTP.")
    return endpoint.rstrip("/")


def validate_provider(config):
    """Validate the routing fields and return the normalized base URL, if any."""
    kind = config.get("kind")
    spec = provider_spec(kind)
    if "endpoint" in config:
        if kind == "bedrock":
            raise ProviderError("Configure an AWS region and optional profile for Bedrock.")
        return _valid_base(config["endpoint"], kind)
    if kind in {"azure", "custom"}:
        raise ProviderError("This provider requires an endpoint URL.")
    return spec.api_base


def _valid_model(model):
    return (
        isinstance(model, str)
        and MODEL_ID.fullmatch(model) is not None
        and not any(part in {"", ".", ".."} for part in model.split("/"))
    )


def _gemini_base(base):
    return base if base.endswith(("/v1", "/v1alpha", "/v1beta")) else base + "/v1beta"


def _credentials(kind, credentials):
    key = credentials.get("api_key")
    azure_token = credentials.get("azure_ad_token") if kind == "azure" else None
    if key and azure_token:
        raise ProviderError("Configure either an Azure API key or an Entra token.")
    if not key and (requires_api_key(kind) or kind == "azure" and not azure_token):
        raise ProviderError("Configure credentials for this provider.", status=401)
    for value in (key, azure_token):
        if value and (not isinstance(value, str) or any(not 33 <= ord(char) <= 126 for char in value)):
            raise ProviderError("Provider credentials must be printable ASCII without whitespace.")
    return key, azure_token


def completion_options(config, model, credentials):
    """Translate a provider and native model ID into keyword arguments to LiteLLM."""
    kind = config.get("kind")
    base = validate_provider(config)
    if not _valid_model(model):
        raise ProviderError("Model ID contains unsupported characters or path segments.", status=400)
    spec = provider_spec(kind)
    options = {"model": f"{spec.prefix}/{model}"}
    if kind == "bedrock":
        for field, option in (("region", "aws_region_name"), ("aws_profile", "aws_profile_name")):
            if config.get(field):
                options[option] = config[field]
        return options

    key, azure_token = _credentials(kind, credentials)
    if kind == "gemini":
        if config.get("endpoint"):
            options["api_base"] = _gemini_base(base)
        # LiteLLM selects the default Gemini API version for each model.
    else:
        options["api_base"] = base
    if key:
        options["api_key"] = key
    if kind == "azure":
        options["api_version"] = config.get("api_version") or AZURE_API_VERSION
        if azure_token:
            options["azure_ad_token"] = azure_token
    elif kind == "custom" and not key:
        # Keep the OpenAI SDK from borrowing the process's OpenAI key.
        options["api_key"] = "nanite-local"
    return options


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_DISCOVERY = build_opener(ProxyHandler({}), _NoRedirect())


def _json_response(url, headers, timeout):
    try:
        request = Request(url, headers={"Accept": "application/json", **headers})
        with _DISCOVERY.open(request, timeout=timeout) as response:
            data = response.read(MAX_DISCOVERY_BYTES + 1)
        if len(data) > MAX_DISCOVERY_BYTES:
            raise ProviderError("Model discovery response exceeds the size limit.")
        parsed = json.loads(data)
        if not isinstance(parsed, dict):
            raise ProviderError("Provider returned an invalid model catalog.")
        return parsed
    except HTTPError as exc:
        exc.close()
        raise ProviderError(f"Model discovery returned HTTP {exc.code}.", status=exc.code) from None
    except (URLError, OSError):
        raise ProviderError("Could not connect to the provider for model discovery.") from None
    except (UnicodeError, ValueError):
        raise ProviderError("Provider returned an invalid model catalog.") from None


def _rows(payload, key):
    rows = payload.get(key)
    if not isinstance(rows, list) or not all(isinstance(item, dict) for item in rows):
        raise ProviderError("Provider returned an invalid model catalog.")
    return rows


def _bedrock_models(config, timeout):
    try:
        import boto3
        from botocore.config import Config
        from botocore.exceptions import BotoCoreError, ClientError
    except ImportError:
        raise ProviderError("Install the gateway runtime to discover Bedrock models.") from None

    deadline = time.monotonic() + timeout
    try:
        session = boto3.Session(profile_name=config.get("aws_profile"), region_name=config.get("region"))
        with closing(session.client("bedrock", config=Config(
            connect_timeout=min(5, timeout), read_timeout=timeout,
            retries={"total_max_attempts": 1}, ignore_configured_endpoint_urls=True,
        ))) as client:
            rows = client.list_foundation_models(byOutputModality="TEXT", byInferenceType="ON_DEMAND")
            models = {item["modelId"] for item in rows.get("modelSummaries", [])}
            if time.monotonic() < deadline:
                paginator = client.get_paginator("list_inference_profiles")
                try:
                    for page in paginator.paginate(PaginationConfig={"MaxItems": 1000}):
                        models.update(item["inferenceProfileId"] for item in page.get("inferenceProfileSummaries", [])
                                      if item.get("status") == "ACTIVE")
                        if time.monotonic() >= deadline:
                            break
                except client.exceptions.AccessDeniedException:
                    # The optional listing uses a distinct IAM permission.
                    pass
    except ClientError as exc:
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        raise ProviderError("Bedrock model discovery failed. Check AWS access and region.", status) from None
    except BotoCoreError:
        raise ProviderError("Bedrock model discovery failed. Check the AWS profile, region and connection.") from None
    return sorted(model for model in models if _valid_model(model))


def discover_models(config, credentials, timeout):
    """Return native model IDs, or None for providers configured with deployment IDs."""
    kind = config.get("kind")
    spec = provider_spec(kind)
    base = validate_provider(config)
    if kind == "bedrock":
        return _bedrock_models(config, timeout)
    if spec.models_path is None:
        return None

    key, _ = _credentials(kind, credentials)
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    path = spec.models_path
    params = {}
    if kind == "anthropic":
        headers = {"X-Api-Key": key, "Anthropic-Version": ANTHROPIC_VERSION}
        # An explicit Anthropic override may be the Messages API URL.
        if base.endswith("/v1/messages"):
            base = base.removesuffix("/messages")
        if base.endswith("/v1"):
            path = "/models"
        params["limit"] = 100
    elif kind == "gemini":
        headers = {"X-Goog-Api-Key": key}
        base, path = _gemini_base(base), "/models"
        params["pageSize"] = 100

    deadline = time.monotonic() + timeout
    models = set()
    for _ in range(MAX_DISCOVERY_PAGES):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ProviderError("Model discovery timed out.", status=504)
        query = f"?{urlencode(params)}" if params else ""
        payload = _json_response(base + path + query, headers, remaining)
        if kind == "gemini":
            for item in _rows(payload, "models"):
                name = item.get("name")
                methods = item.get("supportedGenerationMethods")
                if isinstance(name, str) and isinstance(methods, list) and "generateContent" in methods:
                    models.add(name.removeprefix("models/"))
            cursor = payload.get("nextPageToken")
            cursor_param = "pageToken"
        elif kind == "ollama":
            models.update(item.get("name") or item.get("model") for item in _rows(payload, "models")
                          if isinstance(item.get("name") or item.get("model"), str))
            break
        else:
            models.update(item["id"] for item in _rows(payload, "data") if isinstance(item.get("id"), str))
            cursor = payload.get("last_id") if kind == "anthropic" and payload.get("has_more") else None
            cursor_param = "after_id"
        if not cursor:
            break
        if not isinstance(cursor, str) or len(cursor) > 2048 or cursor == params.get(cursor_param):
            raise ProviderError("Provider returned an invalid model catalog cursor.")
        params[cursor_param] = cursor
    else:
        raise ProviderError("Model discovery exceeded the page limit.")
    return sorted(model for model in models if _valid_model(model))
