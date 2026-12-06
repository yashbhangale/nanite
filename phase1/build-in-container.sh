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

grub_entries=/build/grub-entries.cfg
cp /source/phase1/grub-persistence.cfg "$grub_entries"
if [ "${NANITE_PROFILE:-desktop}" = desktop ]; then
    for directory in desktop/session desktop/modes desktop/live nanite-bar/overlay ai-runtime/overlay ai-gateway/overlay agents/overlay developer-toolkit/overlay; do
        for path in "/source/$directory/"*/; do
            cp -a "$path" "$overlay/"
        done
    done
    for directory in desktop/packages nanite-bar/packages ai-runtime/packages ai-gateway/packages agents/packages developer-toolkit/packages; do
        cp "/source/$directory/"*.list.chroot_install config/package-lists/
    done
    cat /source/desktop/boot/grub.cfg >> "$grub_entries"
    cat /source/desktop/boot/syslinux.cfg >> config/bootloaders/syslinux_common/live.cfg.in
    install -m 0755 /source/developer-toolkit/install-dev.chroot config/hooks/live/8980-nanite-dev.hook.chroot
    install -m 0755 /source/desktop/validate.hook.chroot config/hooks/live/8995-nanite-desktop.hook.chroot
fi
# The source checkout is owned by the builder's user. System files on the
# live filesystem must be owned by root, including desktop launchers and units.
chown -hR 0:0 "$overlay"

# Keep Debian's generated kernel paths and utilities. Add our theme and
# persistence entry to the corresponding upstream GRUB template.
bootloaders=/usr/share/live/build/bootloaders
grub=config/bootloaders/grub-pc
mkdir -p "$grub/nanite"
cp "$overlay/usr/share/grub/themes/nanite/"* "$grub/nanite/"
sed "/^@LINUX_LIVE@$/r $grub_entries" \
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

case "${NANITE_PROFILE:-desktop}" in
    base)
        name=nanite-os-trixie-amd64
        lb config
        ;;
    desktop)
        name=nanite-desktop-trixie-amd64
        lb config --backports true
        ;;
esac
export MKSQUASHFS_OPTIONS="-processors 3"
lb build

install -o "$ARTIFACT_UID" -g "$ARTIFACT_GID" -m 0644 \
    live-image-amd64.hybrid.iso "/artifacts/$name.iso"
install -o "$ARTIFACT_UID" -g "$ARTIFACT_GID" -m 0644 \
    live-image-amd64.packages "/artifacts/$name.packages"
cd /artifacts
sha256sum "$name.iso" > "$name.iso.sha256"
chown "$ARTIFACT_UID:$ARTIFACT_GID" "$name.iso.sha256"
