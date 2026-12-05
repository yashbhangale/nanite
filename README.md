# Nanite OS

**Don't navigate. Just ask.**

Nanite OS Phase 1 is a Debian 13 Trixie live and installable image for x86-64 PCs. It boots to a text console. The live image includes a small X11 session for the Calamares installer.

## Build the ISO

Run from the checkout on an x86-64 host with Docker.

```sh
./build.sh
(cd dist && sha256sum -c nanite-os-trixie-amd64.iso.sha256)
```

The ISO, package manifest, and build logs are written to `dist/`. The builder uses Debian Live Build inside a Trixie container. The active configuration is under [phase1/live-build](phase1/live-build). The original Bookworm/XFCE configuration remains in `auto/` and `config/`, which also supplies selected artwork.

## Boot and install

The ISO includes the packages Calamares needs for offline BIOS and UEFI installation.

1. Flash the hybrid ISO to a USB drive with an image writer, or attach it to a VM as a virtual CD.
2. Boot it in BIOS mode or UEFI mode with Secure Boot disabled.
3. At the live console, run `nanite-install` on tty1 to open Calamares. For Wi-Fi configuration, run `nmtui`.
4. In Calamares, choose your language, keyboard, timezone, target disk, and user. To keep an existing OS, boot using that OS's firmware mode and choose **Install alongside** if offered, or use manual partitioning. Review the partition summary carefully before accepting it.
5. Remove the live media before booting the new system. For installation and encryption tests, use the [disposable VM guide](tests/phase1/README.md).

For a BIOS system where an existing Debian-based installation still controls GRUB, boot that system and run `sudo update-grub` to add the new Nanite installation to its boot menu.

After installation, use `nanite-info` for system information and `nanite-lock` to lock the current text console.

### Persistent USB

On a separate USB drive, prepare an ext4 filesystem labeled `persistence` with a file called `persistence.conf` at its root, containing the line `/ union`. Connect it before booting and select **Nanite OS (persistent live)**.

Project status and test results are tracked in [PROGRESS.md](PROGRESS.md).
