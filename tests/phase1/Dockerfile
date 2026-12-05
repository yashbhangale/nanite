FROM debian:trixie

RUN apt-get update && apt-get install -y --no-install-recommends \
    ovmf qemu-system-x86 qemu-utils \
    && apt-get clean
