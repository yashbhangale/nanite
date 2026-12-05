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

## Phase 3 — Nanite AI Bar

- Verified the GTK4 bar in both compositors and ran a local RAM query from the QEMU live desktop. Automated tests cover command routing, project creation, chat history, and Ollama streaming against a mock HTTP server.
- Chat and command suggestions use a configured Ollama endpoint. Voice input is deferred.

Phases 4–10 are pending.
