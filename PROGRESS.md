# Nanite OS progress

## Phase 1 — Base OS, branding and installation

Implemented from `c95b0fdd`, the Bookworm XFCE prototype. The active build uses Debian 13 Trixie on AMD64, with a console base and an on-demand graphical installer. It reuses Nanite artwork and Debian's Calamares module sequence. The media contains separate offline APT package sets for BIOS GRUB, UEFI GRUB, and encryption.

- Verified BIOS and UEFI live boot in QEMU, virtual Ethernet configuration, and persistence across two BIOS boots from virtual USB media.
- Completed offline Calamares installations on disposable VM disks, with unencrypted ext4 under BIOS and LUKS under UEFI. Booted both installed systems without the ISO, signed in, and confirmed removal of the live installer.
- Verified manual Linux-to-Linux dual boot under BIOS. Calamares installed into free space. The original system and its test file survived. Refreshing the original GRUB detected the second partition, and the second system booted from that menu entry.
- Verified the branded console lock message and the installed GRUB theme. The final ISO refresh adds the lock prompt, hardware clock utility, and corrected GRUB theme assets. The refreshed ISO passed its checksum, content checks, BIOS and UEFI live boot checks, and a Calamares launch check.

The local ISO, SHA-256 checksum, package manifest, and build log are in `dist/`. The tested UEFI configuration uses Secure Boot disabled. Windows coexistence and physical hardware validation remain pending.

## Phase 2 — Lightweight desktop

- Built the Debian 13 desktop image with Hyprland from Trixie backports and a software-rendered Sway fallback.
- Verified Hyprland and the default Wayland desktop on UEFI with QEMU VirtIO graphics. Verified the Sway fallback boot entry under BIOS and a standard virtual display.
- Completed an offline Calamares installation under BIOS and signed in to the installed desktop with the live medium detached. Both sessions use swaybg for wallpapers.

## Phase 3 — Nanite AI Bar

- Verified the GTK4 bar in both compositors and ran a local RAM query from the QEMU live desktop. Selected a model and watched its mock Ollama response stream in the installed desktop. Automated tests cover command routing, project creation, chat history, and the Ollama protocol.
- Chat and command suggestions use a configured Ollama endpoint. Voice input is deferred.

## Phase 4 — Simple Mode and Everything Mode

- Verified the centered command bar and Everything Mode's Waybar on both live desktops. Switched modes with a natural-language command, keyboard shortcut, and the Waybar control.
- Confirmed that the installed system starts in the selected mode after a fresh boot.
- The final desktop ISO passed its SHA-256 check and booted into Hyprland with the dialog tools available and no configuration errors. The ISO, checksum, package manifest, and build logs are in `dist/desktop/`.

Physical hardware and a real Ollama model remained untested at the end of Phase 4.

## Phase 5 — Local runtimes and hardware acceleration

- Added user-local installation for Ollama, llama.cpp, Open WebUI, Hugging Face Hub, ONNX Runtime, and LiteLLM. Runtime services start on demand. Model downloads require an explicit request.
- Added text and JSON hardware detection, including verified compute backends and model suggestions based on available memory. Verified software Vulkan detection in a Debian 13 container. The live image includes Mesa Vulkan and OpenCL tooling and the ROCm probe.
- Ran CPU inference in ONNX Runtime with a locally generated graph. Ran llama.cpp and Ollama 0.30.8 on a generated GGUF in disposable containers. The Ollama run streamed text and usage through Nanite's gateway with networking disabled.
- Verified the pinned Ollama archive and its installation. Its startup check timed out in the build environment. Open WebUI installed with its private Python environment and awaits a startup retest. Real GPU inference remains unverified.

## Phase 6 — Provider gateway

- Added a per-user, socket-activated text chat gateway, provider configuration, desktop keyring credentials, default and fallback routes, timeouts, and local token and estimated cost totals. The AI Bar uses the gateway for AI requests.
- The provider test suite covers all connector settings. A network-blocked LiteLLM check exercised all 12 connector URLs, authentication headers, and redirect rejection. A loopback endpoint verified real LiteLLM streaming and usage accounting. Live cloud accounts remain untested.
- The AI desktop ISO passed SHA-256 verification and booted under UEFI in QEMU. Verified the mode 0600 gateway socket, a disposable keyring credential, and model discovery and streaming through the CLI and AI Bar with a local fixture. The ISO, checksum, manifest, and build logs are in `dist/ai/`.

## Phase 7 — Workspace agent and MCP

- Added an opt-in workspace agent, a bundled MCP stdio client and server, and AI Bar commands for inventory and file digests. Workflows use a read-only workspace in Bubblewrap with a private network namespace. Sharing document text with a selected gateway model requires explicit approval.
- Added user-scoped start and stop, status and resource measurements, output logs, and an audit trail. Verified listing, digest, and text reading inside a real Bubblewrap sandbox.
- Reviewed the upstream projects and licenses for Hermes Agent, OpenHands, Agent Zero, n8n, and Node-RED. The image uses the bundled workspace agent and its three MCP tools.

## Phase 8 — AI/ML and developer toolkit

- Added desktop editors, language tools, compilers, and rootless Podman. The build provisions VSCodium and uv from verified release assets and installs JupyterLab and the scientific Python stack in an isolated environment.
- Added checksum-locked optional profiles for PyTorch, TensorFlow, LLM libraries, computer vision, and an embedded vector store. Published setup commands for Helm, OpenTofu, and the optional Debian client tools.
- Verified the scientific environment and an optional embedded Qdrant collection in Debian 13 containers. The PyTorch and TensorFlow wheel locks resolved during dependency verification.
- The desktop ISO passed SHA-256 verification and booted under UEFI in QEMU. The AI Bar ran the sandboxed inventory workflow and opened VSCodium. The guest also confirmed rootless Podman, an audited systemd-managed workflow, and a working JupyterLab login endpoint.
- All 39 automated tests across Phases 2–8 passed. The ISO, checksum, manifest, and build logs are in `dist/toolkit/`.

Phases 9–10 are pending.
