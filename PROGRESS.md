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
- Ran CPU inference in ONNX Runtime with a locally generated graph. Tested ONNX Runtime and Hugging Face installs and a llama.cpp server on Debian 13 with a generated GGUF. Real GPU inference remains unverified.

Phases 6–10 are pending.
