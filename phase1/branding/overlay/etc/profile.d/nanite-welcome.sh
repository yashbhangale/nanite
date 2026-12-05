# A brief Nanite greeting on interactive text consoles only.
case $- in *i*) ;; *) return ;; esac
[ -t 1 ] || return
[ -n "${NANITE_WELCOME_SHOWN:-}" ] && return
export NANITE_WELCOME_SHOWN=1
printf '\n\033[38;5;208mNanite OS\033[0m - Don\047t navigate. Just ask.\nRun nanite-info for system details.\n\n'
if [ -r /run/nanite-live/welcome ]; then
    cat /run/nanite-live/welcome
fi
