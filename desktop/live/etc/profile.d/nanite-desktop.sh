# Start the desktop from the first local login console.
case $- in *i*) ;; *) return ;; esac
[ -z "${WAYLAND_DISPLAY:-}" ] && [ -z "${DISPLAY:-}" ] || return
[ -z "${NANITE_SESSION_STARTED:-}" ] || return
[ "$(tty 2>/dev/null)" = /dev/tty1 ] || return
[ -d "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}" ] || return

nanite_boot_args=$(cat /proc/cmdline)
case " $nanite_boot_args " in
    *" nanite.install "*)
        export NANITE_SESSION_STARTED=1
        nanite-install
        ;;
    *" nanite.console "*) ;;
    *" nanite.sway "*)
        export NANITE_SESSION_STARTED=1
        nanite-session sway
        ;;
    *)
        if [ ! -e "${XDG_CONFIG_HOME:-$HOME/.config}/nanite/console-only" ]; then
            export NANITE_SESSION_STARTED=1
            if ! nanite-session; then
                printf '%s\n' 'Hyprland could not start. Trying the Sway fallback.'
                nanite-session sway
            fi
        fi
        ;;
esac
unset nanite_boot_args
