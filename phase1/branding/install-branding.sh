#!/bin/sh
# Install the Phase 1 branding overlay into a rootfs staging directory.
# Usage: install-branding.sh REPOSITORY_ROOT ROOTFS_STAGING_ROOT
# Safe to run as an unprivileged user; it writes only beneath ROOTFS_STAGING_ROOT.
set -eu

if [ "$#" -ne 2 ]; then
    echo "Usage: $0 REPOSITORY_ROOT ROOTFS_STAGING_ROOT" >&2
    exit 2
fi
repo=$(CDPATH= cd -- "$1" && pwd)
mkdir -p "$2"
stage=$(CDPATH= cd -- "$2" && pwd)
src="$repo/config/includes.chroot"
[ -d "$src" ] || { echo "Missing existing branding source: $src" >&2; exit 1; }

copy_file() {
    source_path=$1
    target_path=$2
    [ -f "$source_path" ] || { echo "Missing source asset: $source_path" >&2; exit 1; }
    mkdir -p "$(dirname "$target_path")"
    cp -p "$source_path" "$target_path"
}

# Reuse the repository’s authored Nanite assets.
copy_file "$src/usr/share/pixmaps/nanite-logo.png" "$stage/usr/share/pixmaps/nanite-logo.png"
copy_file "$src/usr/share/pixmaps/nanite-logos/nanite-logo.png" "$stage/usr/share/pixmaps/nanite-logos/nanite-logo.png"
copy_file "$repo/wallpaper.png" "$stage/usr/share/grub/themes/nanite/background.png"
copy_file "$repo/wallpaper.png" "$stage/usr/share/backgrounds/nanite-wallpaper.png"
copy_file "$src/usr/share/pixmaps/nanite-logo.png" "$stage/usr/share/plymouth/themes/nanite/nanite-logo.png"
copy_file "$src/usr/share/pixmaps/nanite-logo.png" "$stage/usr/share/icons/hicolor/300x300/apps/nanite-logo.png"

# Tiny config payloads live alongside this script and are copied by path.
base=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cp -a "$base/overlay/." "$stage/"

# live-build can generate a separate /etc/os-release during bootstrap.
mkdir -p "$stage/usr/lib"
copy_file "$base/os-release" "$stage/usr/lib/os-release"
ln -sfn ../usr/lib/os-release "$stage/etc/os-release"
