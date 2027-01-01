-- Programs used throughout the config.
-- Required by keybinds.lua and autostart.lua so a change here applies everywhere.
--
-- Commands are run through `sh -c`, so `~` and shell syntax are fine.

-- The shell (bar, popouts, notifications, OSD, launcher) is Quickshell:
-- ~/.config/quickshell (dotfiles: quickshell/). The launcher's modes are opened
-- over its IPC; `qs ipc show` lists every entry point.
local function launcher(mode) return "qs ipc call launcher toggle " .. mode end

-- The big autostarted apps run in their own systemd scope
-- (app.slice/app-<name>-<pid>.scope). Otherwise they share the session scope
-- with Hyprland, which only root may push to swap, and `away` can't free their
-- RAM for the AI node (2026-11-06: Firefox and most of Vesktop sat in
-- session-N.scope). systemd-run --scope keeps the PID, so the workspace
-- placement in autostart.lua still works. The terminal stays outside on
-- purpose: what runs in it should never be pushed to swap.
local function scoped(name, cmd)
    return "systemd-run --user --scope --slice=app.slice --collect --quiet --unit=app-"
        .. name .. "-$$ " .. cmd
end

return {
    terminal    = "foot",
    -- yazi (in foot) is the everyday file manager, Nautilus the GUI one for
    -- drag and drop, thumbnails and network places. --new-window, or a second
    -- SUPER+CTRL+E would only focus the open one.
    files       = "foot --app-id=yazi yazi",
    fileManager = scoped("nautilus", "nautilus --new-window"),
    browser     = scoped("firefox", "firefox"),
    -- spotify-adblock ships a shared library, not an executable, so it has to
    -- be LD_PRELOADed into spotify. The old config ran "spotify-adblock"
    -- directly, which is not a command -- Spotify never actually autostarted.
    -- Same Wayland flags as spotify.desktop, else it runs blurry under XWayland.
    -- Spotifast (a light native client, 2027-01-01) where it's installed, else Spotify as above. It waits for
    -- the network like Vesktop below. The scope keeps the name "spotify", which `away` looks for.
    music       = scoped("spotify", "sh -c 'if command -v spotifast >/dev/null; then "
        .. "timeout 120 sh -c \"until getent ahosts api.spotify.com >/dev/null; do sleep 0.5; done\"; exec spotifast; fi; "
        .. "exec env LD_PRELOAD=/usr/lib/spotify-adblock.so spotify --enable-features=UseOzonePlatform,WaylandWindowDecorations --ozone-platform=wayland'"),
    -- aerc runs in its own foot window with a fixed app-id, so a window rule
    -- can send it to its workspace without catching every other terminal.
    mail        = scoped("aerc", "foot --app-id=aerc aerc"),
    mailHelp    = "~/.config/scripts/aerc-cheatsheet.sh",
    -- Quick-ask Claude window (Sonnet) on a special workspace; see the script.
    ask         = "~/.config/scripts/claude-ask.sh",
    -- Waits up to 2 min for DNS: at login Vesktop is faster than the network, loads an error page and shows
    -- "Vesktop failed to start" (localStorage denied). Online, the check costs nothing. 30 s was too short:
    -- the address came 33 to 67 s after the link in the last boots, once it took 95 s until online (2027-01-01).
    chat        = scoped("vesktop", "sh -c 'timeout 120 sh -c \"until getent ahosts discord.com >/dev/null; do sleep 0.5; done\"; "
        .. "exec vesktop --enable-features=WaylandWindowDecorations --ozone-platform-hint=auto'"),

    menu        = launcher("apps"),
    emoji       = launcher("emoji"),
    clipboard   = launcher("clipboard"),
    wallpaper   = launcher("wallpaper"),
    screenshot  = launcher("screenshot"),
    session     = launcher("power"),
    notifications = "qs ipc call bar popout notifs",
    powerprofile = "~/.config/scripts/powerprofile.sh",
    touchpad    = "~/.config/scripts/touchpad.sh",
    vault       = "~/.config/scripts/vault.sh",
    idle        = "~/.config/scripts/idle.sh",
    typing      = "~/.config/scripts/homerow.sh",
    larp        = "~/.config/scripts/larp.sh",
    claudeScreen = "~/.config/scripts/claude-screen/capture.py",

    lock        = "hyprlock",
    -- qs under a supervisor that restarts it after a crash; `shell.sh restart`
    -- restarts it on purpose. (The process is `qs`, the symlink, not `quickshell`.)
    shell       = "~/.config/scripts/shell.sh",

    -- Default wallpaper: the theme's. The launcher's picker (SUPER+SHIFT+W) and
    -- `theme set` save their choice to ~/.cache/wallpaper/last, which wins at login
    -- while the file exists. Absolute path (the theme expands `~`): hyprpaper doesn't.
    wallpaperImage = require("lua.theme").wallpaper or "",
}
