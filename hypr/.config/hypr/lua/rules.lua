-- Window and layer rules
-- https://wiki.hypr.land/configuring/core/rules/window-rules/
-- https://wiki.hypr.land/configuring/core/rules/layer-rules/
--
-- Rules are evaluated top to bottom; for a given effect, the LAST match wins.

local ws = require("lua.workspaces")

-- Ignore maximize requests from applications.
hl.window_rule({
    name  = "suppress-maximize",
    match = { class = ".*" },

    suppress_event = "maximize",
})

-- Xwayland sometimes maps empty, borderless utility windows that steal focus
-- and break drags. Block the initial focus and ignore activation requests.
hl.window_rule({
    name  = "fix-xwayland-ghosts",
    match = {
        class      = "^$",
        title      = "^$",
        xwayland   = true,
        float      = true,
        fullscreen = false,
        pin        = false,
    },

    no_initial_focus = true,
    suppress_event   = "activate activatefocus",
})

-- Chat, music and mail get their own workspaces: on the PC the side screen's 1–3,
-- on the laptop 10, 9 and 8 (lua/workspaces.lua).
--
-- The old rules matched `^(Vesktop)$` and `^(Spotify)$`. Both are
-- case-sensitive and the real classes are lowercase (`hyprctl clients` reports
-- `vesktop`), so neither rule ever fired. Matching both spellings fixes it.
hl.window_rule({
    name  = "chat-to-its-workspace",
    match = { class = "^([Vv]esktop|[Dd]iscord)$" },

    workspace = ws.chat .. " silent",
})

hl.window_rule({
    name  = "music-to-its-workspace",
    match = { class = "^([Ss]potify|spotifast)$" },

    workspace = ws.music .. " silent",
})

hl.window_rule({
    name  = "mail-to-its-workspace",
    match = { class = "^(aerc)$" },

    workspace = ws.mail .. " silent",
})

-- Chrome is only the Claude threads' browser (you use Firefox): every Chrome window opens on the
-- virtual screen (workspaces.lua M.agent), where it keeps rendering without ever showing up.
-- `desk chrome` brings it to your screen and `desk chrome back` parks it again.
hl.window_rule({
    name  = "chrome-to-agent-screen",
    match = { class = "^(google-chrome|chromium)$" },

    workspace = ws.agent .. " silent",
})

-- The browser on the TV (~/.local/bin/tv-stream) opens on its virtual screen and never takes the focus.
-- Its window with the buttons goes to workspace 10.
hl.window_rule({
    name  = "tv-browser",
    match = { class = "^(tv-browser)$" },

    workspace        = ws.tv .. " silent",
    fullscreen_state = "2 2",
    no_initial_focus = true,
    suppress_event   = "activate activatefocus maximize",
})
hl.window_rule({
    name  = "tv-panel",
    match = { class = "^(local.tvstream.Panel)$" },

    workspace        = "10 silent",
    float            = true,
    center           = true,
    opacity          = "1 override 1 override",
    no_initial_focus = true,
    suppress_event   = "activate activatefocus",
})

-- The throwaway browser for dubious links (~/.local/bin/dubious): a thick white border that no page
-- inside can draw or hide, so it is never mistaken for the normal Firefox.
hl.window_rule({
    name  = "dubious-links",
    match = { class = "^(org.freedesktop.Xwayland)$", title = "^Xwayland on :66$" },

    border_size  = 6,
    border_color = "rgb(ffffff) rgb(ffffff)",
})

-- Quick-ask Claude (SUPER+D, ~/.config/scripts/claude-ask.sh): floating and
-- centred on its own special workspace, so SUPER+D can hide it and bring it back.
hl.window_rule({
    name  = "claude-ask",
    match = { class = "^(claude-ask)$" },

    workspace = "special:ask silent",
    float     = true,
    size      = "900 600",
    center    = true,
})

-- The aerc cheatsheet (SUPER+H) tiles next to aerc, and takes you there.
hl.window_rule({
    name  = "mail-cheatsheet-to-mail-workspace",
    match = { class = "^(aerc-cheat)$" },

    workspace = tostring(ws.mail),
})

-- Whichever of aerc and its cheatsheet opens second, keep the sheet narrow and
-- on the right. Window rules cannot express a split ratio, so a script does it.
hl.on("window.open", function(win)
    if win.class == "aerc" or win.class == "aerc-cheat" then
        hl.exec_cmd("~/.config/scripts/aerc-cheatsheet.sh arrange " .. win.class)
    end
end)

-- The shell's layers (Quickshell, namespaces qs-*) are blurred. Their
-- backgrounds are translucent black; ignore_alpha keeps the fully transparent
-- parts (around the bar's islands, the launcher's backdrop) unblurred.
hl.layer_rule({
    name  = "blur-shell",
    match = { namespace = "^qs-(bar|popout|notifications|osd)$" },

    blur         = true,
    ignore_alpha = 0.3,
})

-- The launcher dims the screen with a 0.35 black backdrop: only its box
-- (0.88) is blurred, not the whole screen.
hl.layer_rule({
    name  = "blur-launcher",
    match = { namespace = "^qs-launcher$" },

    blur         = true,
    ignore_alpha = 0.5,
})
