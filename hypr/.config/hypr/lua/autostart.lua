-- Autostart
-- https://wiki.hypr.land/configuring/core/autostart/
--
-- `hyprland.start` fires once, when the compositor comes up -- not on
-- `hyprctl reload`. It is the Lua equivalent of the old `exec-once`.

local apps = require("lua.apps")
local host = require("lua.host")
local ws   = require("lua.workspaces")
local theme = require("lua.theme")

hl.on("hyprland.start", function()
    -- Hand the session environment to systemd and D-Bus first, so services
    -- started below (and any portal launched on demand) inherit it.
    hl.exec_cmd(
        "dbus-update-activation-environment --systemd " ..
        "WAYLAND_DISPLAY XDG_CURRENT_DESKTOP=Hyprland HYPRLAND_INSTANCE_SIGNATURE"
    )

    -- Authentication agent, for anything asking for polkit privileges.
    hl.exec_cmd("systemctl --user start hyprpolkitagent")
    -- Before a shutdown, stop the graphical session's services (the agent above, the portals) while this
    -- compositor still runs, so they exit cleanly instead of segfaulting when it goes (`session-close`).
    hl.exec_cmd("systemctl --user start session-close.service")
    hl.exec_cmd("hyprctl output create headless AGENT")   -- the agents' browser screen (monitors.lua)

    -- Hardware lighting off (desktop only; one-shot, nothing keeps running).
    hl.exec_cmd("sh -c 'command -v openrgb >/dev/null && for d in 0 1 2 3 4 5; do openrgb -d $d -m direct -c 000000; done'")

    -- Xft.dpi for X11 apps from the monitor scale (see look.lua's xwayland section).
    hl.exec_cmd("~/.config/scripts/xwayland-dpi.sh")

    -- After a boot that `resume-on-boot` was armed for (nobody typed a password): make sure the session is
    -- locked, then hand the main chat its plan. Does nothing at any other login.
    hl.exec_cmd("~/.local/bin/resume-on-boot login")

    -- The shell: bar, notifications, OSD, launcher and the low-battery
    -- warnings, all in one Quickshell process.
    hl.exec_cmd(apps.shell)

    -- The quick-ask Claude window (SUPER+D) starts hidden, so it opens instantly.
    hl.exec_cmd(apps.ask .. " --preload")

    -- The always-running main Claude chat in tmux window main:1
    -- (`agentic`; does nothing after `agentic off`).
    hl.exec_cmd("~/.local/bin/agentic on --login")

    -- ssh keys from ~/.ssh/config into the agent, with a passphrase window once per login, so scripts
    -- and Claude sessions (no terminal to ask in) can ssh. Cancel it and run `ssh-unlock` later instead.
    hl.exec_cmd("~/.local/bin/ssh-unlock --login")

    -- (`agentic on` above also starts the focus recorder for `journal`, unless agentic is off.)

    -- Obsidian kept running out of sight (virtual screen AGENT), so LiveSync syncs ~/Notes while I don't use
    -- it: notes that Claude threads write reach the other machine (`vault-sync`; the launcher brings it here).
    -- After the environment import above, so it starts with WAYLAND_DISPLAY.
    hl.exec_cmd("systemctl --user start vault-sync.service")

    -- Keychron Q1 lighting off while every screen is off, back on with them (`q1 light follow`).
    -- Idles cheaply when the keyboard is not plugged in.
    hl.exec_cmd("systemctl --user start q1-light.service")

    -- Wallpaper: start hyprpaper without a config file, wait for its socket, then
    -- set the last picked wallpaper over IPC. hyprpaper.conf only turns off the
    -- splash text (on by default since hyprpaper 0.8); the old preload/wallpaper
    -- lines there were ignored, so the picture is set here.
    hl.exec_cmd(string.format([[
        hyprpaper &
        for _ in $(seq 1 50); do
            hyprctl hyprpaper listactive >/dev/null 2>&1 && break
            sleep 0.2
        done
        w=$(cat "$HOME/.cache/wallpaper/last" 2>/dev/null)
        [ -f "$w" ] || w="%s"
        hyprctl hyprpaper wallpaper ",$w" >/dev/null 2>&1
    ]], apps.wallpaperImage))

    -- Clipboard history.
    hl.exec_cmd("wl-paste --type text  --watch cliphist store")
    hl.exec_cmd("wl-paste --type image --watch cliphist store")

    -- Laptop: always start quiet; opt into Performance with SUPER+F2.
    -- The desktop has no asusctl; it goes quiet through `away` (pc-quiet).
    if not host.is_pc then hl.exec_cmd(apps.powerprofile .. " quiet") end

    -- Idle handling: dim, lock, screen off, and suspend on battery (the
    -- desktop: lock + quiet mode, never suspend).
    -- See idle.sh for the timings and why it is a script.
    hl.exec_cmd(apps.idle)

    -- The theme's cursor, GTK theme, icons and light/dark preference. On Wayland,
    -- GTK apps take their theme from gsettings rather than settings.ini, and
    -- libadwaita apps, Firefox, Chrome and web pages' prefers-color-scheme follow
    -- color-scheme (via the portal). `cursor.sync_gsettings_theme` usually covers
    -- the cursor, but setting it explicitly survives other tools overwriting it.
    -- `theme set` changes the same keys while the session runs.
    local function gset(key, value)
        if value then
            hl.exec_cmd(string.format("gsettings set org.gnome.desktop.interface %s '%s'", key, value))
        end
    end
    gset("cursor-theme", theme.cursor_theme)
    gset("cursor-size", theme.cursor_size)
    gset("gtk-theme", theme.gtk_theme)
    gset("color-scheme", theme.color_scheme)
    gset("icon-theme", theme.icon_theme)

    -- The theme's own login step (themes/<name>/hooks/enter; root has none),
    -- e.g. nekosec's picture daemon. `theme set` runs it on a switch.
    hl.exec_cmd(os.getenv("HOME") .. "/.local/bin/theme hook enter")

    -- Applications, each on its own workspace, without stealing focus.
    hl.exec_cmd(apps.terminal, { workspace = "1 silent" })
    hl.exec_cmd(apps.browser,  { workspace = "2 silent" })
    hl.exec_cmd(apps.mail,     { workspace = ws.mail .. " silent" })
    hl.exec_cmd(apps.music,    { workspace = ws.music .. " silent" })
    -- The old config passed `%U` to vesktop. That is a .desktop field code and
    -- means nothing on a command line -- vesktop received it as a literal
    -- argument.
    hl.exec_cmd(apps.chat,     { workspace = ws.chat .. " silent" })
end)
