# Nanite OS

**Don't navigate. Just ask.**

Nanite OS is a Debian 13 Trixie live and installable system for x86-64 PCs. The desktop image starts Hyprland and includes Sway as a lightweight fallback. It supports Simple and Everything modes and the Nanite AI Bar.

## Build

Run from the checkout on an x86-64 Linux host with Docker.

```sh
./build.sh
(cd dist && sha256sum -c nanite-desktop-trixie-amd64.iso.sha256)
```

The builder runs Debian Live Build in a container. It writes the ISO, manifest, checksum, and logs to `dist/`. To build the Phase 1 console image, run `./build.sh dist base`.

## Boot and install

1. Flash the hybrid ISO to a USB drive with an image writer, or attach it as a virtual CD.
2. Boot in BIOS mode or UEFI mode with Secure Boot disabled. Choose **Nanite OS (Sway fallback)** if you need the software-rendered fallback.
3. Choose **Install Nanite OS** from the boot menu for offline installation. In console mode, you can run `nanite-install` yourself.
4. In Calamares, choose your language, keyboard, timezone, target disk, and user. To retain an existing OS, boot using that OS’s firmware mode and use free space or the guided **Install alongside** option when available. Review the partition summary before continuing.
5. Remove the live media before booting the installed system. Sign in on tty1 to start the desktop.

If an existing Debian-based installation still controls the BIOS GRUB menu, boot that system and run `sudo update-grub` to add Nanite.

### Desktop shortcuts

| Shortcut | Action |
|---|---|
| Super+Space | Open or focus the Nanite AI Bar |
| Super+Shift+S | Simple Mode |
| Super+Shift+E | Everything Mode |
| Super+Enter | Terminal |
| Super+D | Application launcher |
| Super+E | Files |
| Super+N / Super+B / Super+A | Network / Bluetooth / audio settings |
| Super+L | Lock the desktop |
| Print / Shift+Print | Screen / region screenshot |

Simple Mode presents the wallpaper and a centered command bar. Everything Mode shows Waybar with the app launcher, workspaces, clock, system tray, and status controls. Switch modes from the bar or keyboard. Nanite remembers the last mode per user.

To keep a console-only login, create `~/.config/nanite/console-only`. Start a desktop manually with `nanite-session` or `nanite-session sway`. See [desktop configuration](desktop/session/README.md) and [AI Bar setup](nanite-bar/README.md).

### Local and cloud AI

Run `nanite-hardware` to see supported compute backends and suggested models. Install an inference runtime on demand with `nanite-runtime`. The Nanite AI Bar uses the same gateway as `nanite-ai`.

- [Install and use local AI runtimes](ai-runtime/README.md)
- [Configure providers and fallback routes](ai-gateway/README.md)

### Agent workflows

Use the [workspace agent](agents/README.md) to run read-only project workflows and approved document summaries.

### Developer toolkit

The desktop includes VSCodium, Neovim, Git, Python, uv, Node.js, compilers, CMake, rootless Podman, and an isolated JupyterLab environment. See the [developer toolkit guide](developer-toolkit/README.md) for ML profiles and optional developer tools.

### Persistent USB

Prepare an ext4 filesystem labeled `persistence` on a USB drive. Put a file named `persistence.conf` at its root with the line `/ union`. Connect it before booting and select **Nanite OS (persistent live)**.

See [PROGRESS.md](PROGRESS.md) for implementation status and test results.
