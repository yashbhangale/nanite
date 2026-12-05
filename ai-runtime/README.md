# Local AI runtime

Run `nanite-hardware` for available RAM, detected GPUs and VRAM, verified compute backends, and suggested Ollama models. `nanite-hardware --json` returns the same information for applications. GPU memory and acceleration can be reported as unknown when the driver or device is unavailable.

## Ollama

```sh
nanite-runtime install ollama
nanite-runtime start ollama
nanite-runtime status ollama
```

When you want to download a model, pass its exact tag to `nanite-runtime pull`. For example, `nanite-runtime pull qwen2.5:0.5b` requests the 0.5B Qwen 2.5 model. Check `nanite-hardware` for a recommendation for your machine. Then use **Super+Space**, choose the model, and type `Ask AI: Hello`. The gateway can start the managed Ollama service on a chat request. Use `nanite-runtime stop ollama` to stop it.

## Other runtimes and tools

| Component | Install | Use |
|---|---|---|
| llama.cpp | `nanite-runtime install llama.cpp` | `nanite-runtime start llama.cpp --model /path/to/model.gguf` |
| Open WebUI | `nanite-runtime install open-webui` | `nanite-runtime start open-webui`, then open `http://127.0.0.1:3000` |
| Hugging Face Hub | `nanite-runtime install huggingface` | `nanite-runtime run huggingface --help` |
| ONNX Runtime | `nanite-runtime install onnxruntime` | `nanite-runtime run onnxruntime -c 'import onnxruntime; print(onnxruntime.get_available_providers())'` |
| LiteLLM | `nanite-runtime install litellm` | Configure [Nanite AI providers](../ai-gateway/README.md) |

These installs write to your user data directory. Open WebUI installs a private Python 3.12 environment and starts in offline mode with the local Ollama endpoint. Each service listens on loopback and starts when requested. The ISO contains the launchers and acceleration probes. Model weights are fetched only by an explicit pull or download.

## Acceleration

- **NVIDIA** uses the Ollama build with the NVIDIA driver and GPU device nodes. Use a driver version compatible with the GPU and the installed Ollama release.
- **AMD** uses Ollama's ROCm add-on on supported hardware. `nanite-runtime install ollama --backend rocm` selects that add-on explicitly. Mesa Vulkan is another option for compatible hardware.
- **Intel** uses Mesa Vulkan on supported GPUs. Use the Vulkan build of llama.cpp for GPU inference.
- **OpenCL** is available through Mesa's Rusticl on supported drivers. Set `RUSTICL_ENABLE=iris` for Intel or `RUSTICL_ENABLE=radeonsi` for AMD when testing a driver that requires opt-in.
- **CPU** is available without GPU drivers. Use `--backend cpu` to choose it explicitly. The ONNX Runtime install provides CPU inference.

Ollama and llama.cpp select a backend from the detected capabilities when an explicit selection is omitted. Use `nanite-runtime install llama.cpp --backend vulkan` to choose the Vulkan build directly.
