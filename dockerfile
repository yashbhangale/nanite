FROM debian:trixie

RUN apt-get update && apt-get install -y --no-install-recommends \
    apt-utils ca-certificates debian-archive-keyring debootstrap dosfstools isolinux \
    live-build mtools squashfs-tools syslinux-common xorriso \
    && apt-get clean

WORKDIR /build
