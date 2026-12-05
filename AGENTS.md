# Nanite OS

Read `PROGRESS.md` and `ROADMAP.md` before starting work. Build configuration starts in `phase1/live-build` and stages the desktop and AI Bar overlays for the desktop profile. Build in the isolated Docker builder and test with disposable VM image files. Keep test results in `PROGRESS.md`. Keep ISO images, credentials, and other generated artifacts out of Git.

## Host availability

The project owner's Linux laptop also runs K3s. Never reboot, shut down, suspend, hibernate, or log out of that host, including through scripts, packages, or automation. Leave host reboot tests to the owner. Do not stop or restart K3s, networking, SSH, Tailscale, the display/login session, or other availability-critical services without explicit authorization for that specific service interruption. Test guest reboot and installation only inside disposable VMs. Never attach or modify physical disks as part of automated ISO validation.
