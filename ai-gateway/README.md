# Nanite AI gateway

The AI Bar and `nanite-ai` use the same per-user gateway. It serves text chat over a private Unix socket. The socket starts a worker for each request. Local Ollama works with the standard system Python. Install LiteLLM to use cloud providers or an OpenAI-compatible endpoint such as llama.cpp.

```sh
nanite-runtime install litellm
nanite-ai provider add work openai --model YOUR_MODEL --timeout 45
nanite-ai key set work
nanite-ai provider test work
nanite-ai default work:YOUR_MODEL
nanite-ai chat 'Hello'
```

The key prompt stores credentials in your unlocked desktop keyring. When using an environment-based credential, pass its variable name as `--api-key-env VAR` and make the variable available to the systemd user session. Use a user environment file or import the variable from your shell with `systemctl --user import-environment VAR`. Provider configuration stores variable names and endpoints. Usage records store model IDs, request status, token counts and cost estimates.

Keyring entries are associated with provider names. Use a new name for a different provider or endpoint to give it a separate credential.

## Provider setup

| Provider | Kind | Required setup |
|---|---|---|
| Ollama | `ollama` | The built-in `ollama` profile uses `http://127.0.0.1:11434`. Add another alias for a separate server. |
| OpenAI, Anthropic Claude, Google Gemini, OpenRouter | `openai`, `anthropic`, `gemini`, `openrouter` | API key |
| Hugging Face, Mistral, Groq, DeepSeek | `huggingface`, `mistral`, `groq`, `deepseek` | API key |
| AWS Bedrock | `bedrock` | AWS credential chain, optionally `--region REGION --aws-profile PROFILE`. Use a foundation model or inference profile ID. |
| Azure OpenAI | `azure` | `--endpoint` with your resource URL, one or more deployment IDs using `--model`, and an API key or Microsoft Entra token. Use `--api-version` if your deployment needs a particular API version. |
| Custom OpenAI-compatible | `custom` | `--endpoint` with the API base including its version prefix, such as `http://127.0.0.1:8081/v1` for local llama.cpp. Add a key if the server requires one. |

For an Azure Entra token, use `nanite-ai key set NAME --field azure_ad_token` or configure `--azure-ad-token-env VAR` to supply a current token from the user session.

Use `nanite-ai provider discover NAME` to see server-reported model IDs. Add `--save` to include them in the AI Bar catalog. `nanite-ai provider test NAME --model MODEL` sends a short inference request and may incur API charges. Azure uses the deployment IDs supplied when adding the profile. Press **Refresh models** in the AI Bar after changing provider settings.

## Defaults and fallback

The built-in default uses an installed local Ollama model when available. Set a specific default with `nanite-ai default NAME:MODEL`. With a default configured, the AI Bar lists a `default` selection. Choose a specific model to pin a request to its provider, or choose `default` to use the gateway's ordered routes.

```sh
nanite-ai fallback ollama:YOUR_LOCAL_MODEL backup:YOUR_BACKUP_MODEL
nanite-ai usage
```

Fallback applies to the default route when a timeout, rate limit, or service error occurs before any output. A selected fallback receives the request and its conversation context. Choose destinations that are appropriate for your data. Usage reports provider-supplied tokens where available and estimated USD where rates are known. For custom rates, set both `--input-usd-per-million` and `--output-usd-per-million` on the provider. Unpriced requests are counted separately.

## API for applications

The socket is `${XDG_RUNTIME_DIR}/nanite-ai.sock`. It supports `GET /v1/models` and `POST /v1/chat/completions` with a text `messages` array, an optional `model`, and streaming via `"stream": true`. A request can include `max_tokens` or `max_completion_tokens`. Send a provider-prefixed model ID or use `default`.

```sh
curl --unix-socket "${XDG_RUNTIME_DIR}/nanite-ai.sock" http://localhost/v1/models
```

Python applications can use `from nanite_ai import GatewayClient`. Users who relied on a direct Ollama connection can set `NANITE_AI_DIRECT_OLLAMA=1` and retain their existing `NANITE_OLLAMA_URL` settings in the AI Bar.
