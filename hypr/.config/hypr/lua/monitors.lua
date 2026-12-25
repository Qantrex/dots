-- Monitors
-- https://wiki.hypr.land/configuring/core/monitors/

-- Each machine gets its own layout: the same port name means different things
-- on the laptop (HDMI mirrors the panel) and the desktop (HDMI is the main screen).
local host = require("lua.host")

if host.is_pc then
    -- Main screen, matched by model so it stays right whichever port it's on.
    hl.monitor({
        output   = "desc:AOC Q27G2G4",
        mode     = "2560x1440@144",
        position = "0x0",
        scale    = 1.25,
        -- Adaptive sync in fullscreen only (games), no tearing (owner, 2026-12-12): cap a game at
        -- about 141 fps so it stays inside the range and vsync never adds lag.
        vrr      = 2,
    })

    -- Side screen, in reversed portrait (transform 3 = 270 degrees).
    hl.monitor({
        output    = "desc:AOC 27G2G8",
        mode      = "1920x1080@240",
        position  = "2048x0",
        scale     = 1,
        transform = 3,
        vrr       = 2, -- adaptive sync in fullscreen only
    })
else
    -- Internal laptop panel (Samsung, 2880x1800). scale 2 gives a 1440x900 logical
    -- workspace, which keeps text sharp without fractional-scaling artifacts.
    hl.monitor({
        output   = "eDP-1",
        mode     = "2880x1800@90",
        position = "0x0",
        scale    = 2,
    })

    -- External HDMI output mirrors the laptop panel.
    hl.monitor({
        output   = "HDMI-A-1",
        mode     = "1920x1080@60",
        position = "auto",
        scale    = 1,
        mirror   = "eDP-1",
    })
end

-- AGENT: a virtual (headless) screen nobody sees, for the browser Claude threads drive. Chrome only draws a
-- window that is on a shown workspace (on a hidden one: no frames, screenshots time out, clicks get lost;
-- render_unfocused did not help, 2026-11-29), and a workspace on this screen counts as shown. autostart.lua
-- creates it; it sits far from the real screens so the pointer can never reach it. `desk chrome` brings
-- Chrome over when you need it (a login, a captcha).
hl.monitor({
    output   = "AGENT",
    mode     = "1440x900@30",
    position = "20000x20000",
    scale    = 1,
})

-- TV: a virtual screen that `tv-stream start` creates and `tv-stream stop` removes; Sunshine sends it to the TV.
hl.monitor({
    output   = "TV",
    mode     = "1920x1080@60",
    position = "30000x20000",
    scale    = 1,
})

-- Catch-all for anything else plugged in. Must stay last.
hl.monitor({
    output   = "",
    mode     = "preferred",
    position = "auto",
    scale    = "auto",
})
