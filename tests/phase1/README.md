# Phase 1 VM checks

Run the launcher on an x86-64 machine with QEMU and OVMF. The launcher uses a separate virtual disk file in each test directory. For example:

```sh
tests/phase1/iso-smoke.sh dist/nanite-os-trixie-amd64.iso bios .build/vm-bios
tests/phase1/iso-smoke.sh dist/nanite-os-trixie-amd64.iso uefi .build/vm-uefi
tests/phase1/iso-smoke.sh --installed uefi .build/vm-uefi
```

- In both firmware modes, verify the boot menu, live login, `nanite-info`, and networking. Launch Calamares from tty1 using `nanite-install`.
- Install on the disposable disk. Reopen the guest with `--installed` to check the bootloader, user login, APT sources, and removal of the live user and installer.
- Repeat with encryption enabled. Confirm the unlock prompt accepts the passphrase before the installed system starts.
- To test dual boot, first install a second OS on a disposable virtual disk. Reuse that disk and firmware variables. Install Nanite alongside it, then boot both entries and verify the existing filesystem still contains its original data.
- To test persistence, place an ext4 filesystem image named `persistence.img` in the data directory. Its filesystem label must be `persistence`, and its root must contain `persistence.conf` with the line `/ union`. Choose the persistent live entry, create a file in the live home directory, and check that the file exists after the guest boots again.
