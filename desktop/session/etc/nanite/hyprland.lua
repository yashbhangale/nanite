-- Nanite defaults for Hyprland 0.55. Copy to ~/.config/hypr/hyprland.lua to customize.
hl.monitor({ output = "", mode = "preferred", position = "auto", scale = "auto" })
hl.config({
    general = { gaps_in = 5, gaps_out = 12, border_size = 2, layout = "dwindle",
        col = { active_border = "rgba(68d8eaff)", inactive_border = "rgba(384455ff)" } },
    decoration = { rounding = 8, blur = { enabled = false } },
    -- The login profile handles startup failure by falling back to Sway.
    misc = { disable_hyprland_logo = true, force_default_wallpaper = 0, disable_watchdog_warning = true },
    input = { follow_mouse = 1 },
})
hl.on("hyprland.start", function() hl.exec_cmd("nanite-desktop-start") end)
local function run(key, command, flags) hl.bind(key, hl.dsp.exec_cmd(command), flags or {}) end
run("SUPER + RETURN", "foot")
run("SUPER + E", "thunar")
run("SUPER + D", "wofi --show drun")
run("SUPER + SPACE", "nanite-bar")
run("SUPER + SHIFT + S", "nanite-mode set simple")
run("SUPER + SHIFT + E", "nanite-mode set everything")
run("SUPER + N", "nm-connection-editor")
run("SUPER + B", "blueman-manager")
run("SUPER + A", "pavucontrol")
run("SUPER + L", "hyprlock -c /etc/nanite/hyprlock.conf")
run("PRINT", "nanite-screenshot full")
run("SHIFT + PRINT", "nanite-screenshot region")
hl.bind("SUPER + Q", hl.dsp.window.close())
hl.bind("SUPER + V", hl.dsp.window.float({ action = "toggle" }))
hl.bind("SUPER + F", hl.dsp.window.fullscreen())
hl.bind("SUPER + SHIFT + Q", hl.dsp.exec_cmd("hyprctl dispatch 'hl.dsp.exit()'"))
for _, dir in ipairs({"left", "right", "up", "down"}) do
    hl.bind("SUPER + " .. dir, hl.dsp.focus({ direction = dir }))
end
for i = 1, 10 do
    local key = i % 10
    hl.bind("SUPER + " .. key, hl.dsp.focus({ workspace = i }))
    hl.bind("SUPER + SHIFT + " .. key, hl.dsp.window.move({ workspace = i }))
end
hl.bind("SUPER + mouse:272", hl.dsp.window.drag(), { mouse = true })
hl.bind("SUPER + mouse:273", hl.dsp.window.resize(), { mouse = true })
run("XF86AudioRaiseVolume", "wpctl set-volume -l 1 @DEFAULT_AUDIO_SINK@ 5%+", { locked = true, repeating = true })
run("XF86AudioLowerVolume", "wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%-", { locked = true, repeating = true })
run("XF86AudioMute", "wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle", { locked = true })
run("XF86AudioMicMute", "wpctl set-mute @DEFAULT_AUDIO_SOURCE@ toggle", { locked = true })
run("XF86MonBrightnessUp", "brightnessctl set 5%+", { locked = true, repeating = true })
run("XF86MonBrightnessDown", "brightnessctl set 5%-", { locked = true, repeating = true })
