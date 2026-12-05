# Phase 1 branding

`install-branding.sh REPO_ROOT ROOTFS_STAGING_ROOT` copies the branding overlay and existing Nanite artwork into a fresh, writable root filesystem staging directory. The top-level build invokes it before `lb config`.

- **Identity** uses `/usr/lib/os-release`, the login banner, terminal welcome, and `nanite-info`. The build registers a package diversion to retain Nanite release metadata across Debian updates.
- **Console lock** uses `nanite-lock` on the installed system and authenticates with Debian's `vlock`.
- **Boot** uses a Nanite theme for installed GRUB and the UEFI ISO menu. The Plymouth logo also covers the encrypted-disk passphrase prompt.
- **Installer** uses a Nanite wallpaper, icon, and accent palette in the live-only graphical session. General-purpose graphical lock screens belong with the Phase 2 compositor.
