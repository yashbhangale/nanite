"""Run a single request in the optional LiteLLM environment."""

import json
import math
import os
import sys
from contextlib import redirect_stdout

from providers import ProviderError, discover_models

OUTPUT = sys.stdout
os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
os.environ["LITELLM_LOCAL_ANTHROPIC_BETA_HEADERS"] = "true"
os.environ["LITELLM_TELEMETRY_DISABLED"] = "true"
os.environ["LITELLM_LOG"] = "ERROR"
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["AWS_IGNORE_CONFIGURED_ENDPOINT_URLS"] = "true"
for name in ("GEMINI_API_BASE", "AZURE_API_TYPE", "AZURE_API_KEY", "AZURE_OPENAI_API_KEY", "AZURE_AD_TOKEN"):
    os.environ.pop(name, None)


def emit(event):
    OUTPUT.write(json.dumps(event, allow_nan=False) + "\n")
    OUTPUT.flush()


def chat(payload):
    import httpx
    import litellm
    from litellm.llms.custom_httpx.http_handler import HTTPHandler

    litellm.suppress_debug_info = True
    litellm.turn_off_message_logging = True
    litellm.disable_hf_tokenizer_download = True
    options = payload["options"]
    finish = "stop"
    usage = None
    with httpx.Client(follow_redirects=False, timeout=payload["timeout"], trust_env=False) as client:
        litellm.client_session = client
        if not options["model"].startswith(("openai/", "azure/")):
            options["client"] = HTTPHandler(client=client, follow_redirects=False)
        response = litellm.completion(
            **options, messages=payload["messages"], stream=True,
            stream_options={"include_usage": True}, max_tokens=payload["max_tokens"],
            timeout=payload["timeout"], num_retries=0,
        )
        for chunk in response:
            if getattr(chunk, "usage", None) is not None:
                usage = chunk.usage
            for choice in chunk.choices:
                if fragment := getattr(choice.delta, "content", None):
                    emit({"text": fragment})
                if getattr(choice, "finish_reason", None):
                    finish = choice.finish_reason
    prompt = getattr(usage, "prompt_tokens", None)
    completion = getattr(usage, "completion_tokens", None)
    usd = None
    if prompt is not None and completion is not None:
        try:
            a, b = litellm.cost_per_token(model=options["model"], prompt_tokens=prompt,
                                          completion_tokens=completion)
            candidate = a + b
            if math.isfinite(candidate) and candidate >= 0:
                usd = candidate
        except Exception:
            pass
    emit({"done": True, "prompt": prompt, "completion": completion, "usd": usd, "reason": finish})


def main():
    payload = json.load(sys.stdin)
    with redirect_stdout(sys.stderr):
        if payload["action"] == "discover":
            emit({"done": True, "models": discover_models(
                payload["provider"], payload["credentials"], payload["timeout"]
            )})
        else:
            chat(payload)


if __name__ == "__main__":
    try:
        main()
    except ProviderError as error:
        emit({"error": str(error), "status": getattr(error, "status", None) or 502})
    except ImportError:
        emit({"error": "The LiteLLM environment is incomplete. Reinstall it with nanite-runtime.", "status": 503})
    except Exception as error:
        status = getattr(error, "status_code", None)
        if not isinstance(status, int) or not 400 <= status <= 599:
            status = 504 if isinstance(error, TimeoutError) else 502
        emit({"error": f"The provider request failed (HTTP {status}). Check its connection and model.", "status": status})
