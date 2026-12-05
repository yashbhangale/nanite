#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 3 || ( $2 != bios && $2 != uefi ) ]]; then
    echo "Usage: $0 <ISO | --installed> <bios | uefi> <VM data directory>" >&2
    exit 2
fi

medium=$1
firmware=$2
mkdir -p -- "$3"
data=$(cd -- "$3" && pwd -P)
disk=$data/nanite.qcow2
vars=$data/uefi-vars.fd

for file in "$disk" "$vars" "$data/persistence.img"; do
    if [[ -L $file || ( -e $file && ! -f $file ) ]]; then
        echo "Expected a regular VM image file at $file" >&2
        exit 2
    fi
done

if [[ $medium == --installed ]]; then
    [[ -f $disk ]] || { echo "No installed disk at $disk" >&2; exit 2; }
    boot=(-boot order=c)
else
    [[ -f $medium ]] || { echo "ISO not found: $medium" >&2; exit 2; }
    boot=(-boot order=d -cdrom "$medium")
fi

if [[ ! -f $disk ]]; then
    qemu-img create -q -f qcow2 "$disk" 16G
fi

args=(
    -machine q35 -m 2048 -smp 2 -no-reboot
    -nic user,model=virtio-net-pci
    -drive "if=virtio,format=qcow2,file=$disk"
    -display "${DISPLAY_BACKEND:-gtk}"
)
if [[ $firmware == uefi ]]; then
    code=${OVMF_CODE:-/usr/share/OVMF/OVMF_CODE_4M.fd}
    template=${OVMF_VARS_TEMPLATE:-/usr/share/OVMF/OVMF_VARS_4M.fd}
    if [[ ! -f $vars ]]; then cp -- "$template" "$vars"; fi
    args+=(-drive "if=pflash,format=raw,readonly=on,file=$code"
           -drive "if=pflash,format=raw,file=$vars")
fi
if [[ -f $data/persistence.img ]]; then
    args+=(-device qemu-xhci
           -drive "if=none,id=persist,format=raw,file=$data/persistence.img"
           -device usb-storage,drive=persist,removable=on)
fi
if [[ -w /dev/kvm ]]; then
    args+=(-accel kvm -cpu host)
else
    args+=(-accel tcg)
fi

exec qemu-system-x86_64 "${args[@]}" "${boot[@]}"
