# Desktop sessions

`nanite-session` starts Hyprland. `nanite-session sway` starts the software-rendered Sway fallback. Use either from a local text console. The desktop image starts Hyprland automatically from tty1 and tries Sway if Hyprland fails.

The system configurations are `/etc/nanite/hyprland.lua` and `/etc/nanite/sway.conf`. Hyprland uses automatic output positioning and scaling. Use `hyprctl monitors` or `swaymsg -t get_outputs` to identify a display. Override output settings in `~/.config/hypr/hyprland.lua` or `~/.config/sway/config` as needed. Copy the system configuration first to retain Nanite's startup and keyboard shortcuts.

Use `nanite-mode status` to inspect the preferred and current mode. The preference and wallpaper live under `~/.config/nanite/`. Both compositors use Waybar in Everything Mode, PipeWire and WirePlumber for audio, NetworkManager, Blueman, Mako, and the compositor-specific desktop portal.
