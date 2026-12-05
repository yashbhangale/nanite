#!/bin/sh
set -eu
# Serialize builders sharing the package and bootstrap cache.
exec 9>/build/cache/.nanite.lock
flock 9

cp -a /source/phase1/live-build/. /build/
overlay=/build/config/includes.chroot
/source/phase1/branding/install-branding.sh /source "$overlay"
cp -a /source/phase1/installer/. "$overlay/"
install -m 0644 /source/distributor-logo.png "$overlay/etc/calamares/branding/nanite/logo.png"
install -m 0755 /source/phase1/installer-hook.chroot config/hooks/live/8800-nanite-installer.hook.chroot

# Keep Debian's generated kernel paths and utilities. Add our theme and
# persistence entry to the corresponding upstream GRUB template.
bootloaders=/usr/share/live/build/bootloaders
grub=config/bootloaders/grub-pc
mkdir -p "$grub/nanite"
cp "$overlay/usr/share/grub/themes/nanite/"* "$grub/nanite/"
sed '/^@LINUX_LIVE@$/r /source/phase1/grub-persistence.cfg' \
    "$bootloaders/grub-pc/grub.cfg" > "$grub/grub.cfg"
sed '/^set default=0$/a set timeout=8' "$bootloaders/grub-pc/config.cfg" > "$grub/config.cfg"
sed 's/Boot menu/Nanite OS/' "$bootloaders/syslinux_common/menu.cfg" \
    > config/bootloaders/syslinux_common/menu.cfg
logo=$(base64 -w 0 "$overlay/usr/share/pixmaps/nanite-logo.png")
sed "s|@NANITE_LOGO@|$logo|" /source/phase1/branding/syslinux-splash.svg \
    > config/bootloaders/syslinux_common/splash.svg
mkdir -p config/bootloaders/isolinux
sed 's/^timeout 0$/timeout 80/' "$bootloaders/isolinux/isolinux.cfg" \
    > config/bootloaders/isolinux/isolinux.cfg

lb config
export MKSQUASHFS_OPTIONS="-processors 3"
lb build

name=nanite-os-trixie-amd64
install -o "$ARTIFACT_UID" -g "$ARTIFACT_GID" -m 0644 \
    live-image-amd64.hybrid.iso "/artifacts/$name.iso"
install -o "$ARTIFACT_UID" -g "$ARTIFACT_GID" -m 0644 \
    live-image-amd64.packages "/artifacts/$name.packages"
cd /artifacts
sha256sum "$name.iso" > "$name.iso.sha256"
chown "$ARTIFACT_UID:$ARTIFACT_GID" "$name.iso.sha256"
