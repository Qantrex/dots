-- Larp mode (SUPER+SHIFT+L, ~/.config/scripts/larp.sh): the r/unixporn showcase.
--
-- Everything here is tied to the showcase's own workspace or to its windows (foot with an app-id
-- larp-<name>), so nothing has to be switched back when it ends.

local M = { workspace = "name:larp" }

-- The showcase as rows of { window, share of the row }. A missing window (its program isn't installed, or
-- you closed it) leaves its room to the others; any other window you open there gets a row at the bottom.
local rows = {
    { height = 0.41, { "larp-fetch", 0.42 }, { "larp-clock", 0.29 }, { "larp-bonsai", 0.29 } },
    { height = 0.39, { "larp-btop", 0.55 }, { "larp-toy", 0.45 } },
    { height = 0.20, { "larp-cava", 1 } },
}

local function arrange(ctx)
    local by_class, others = {}, {}
    for _, t in ipairs(ctx.targets) do
        local class = t.window and t.window.class or ""
        if class:match("^larp%-") and not by_class[class] then by_class[class] = t
        else table.insert(others, t) end
    end

    local shown, total = {}, 0
    local function add(height, cells)
        if #cells == 0 then return end
        table.insert(shown, { height = height, cells = cells })
        total = total + height
    end
    for _, row in ipairs(rows) do
        local cells = {}
        for _, cell in ipairs(row) do
            local target = by_class[cell[1]]
            if target then
                table.insert(cells, { target = target, share = cell[2] })
                by_class[cell[1]] = nil
            end
        end
        add(row.height, cells)
    end
    for _, t in pairs(by_class) do table.insert(others, t) end
    local rest = {}
    for _, t in ipairs(others) do table.insert(rest, { target = t, share = 1 }) end
    add(0.4, rest)

    local a, y = ctx.area, 0
    for _, row in ipairs(shown) do
        local h, sum, x = a.h * row.height / total, 0, 0
        for _, cell in ipairs(row.cells) do sum = sum + cell.share end
        for _, cell in ipairs(row.cells) do
            local w = a.w * cell.share / sum
            cell.target:place({ x = a.x + x, y = a.y + y, w = w, h = h })
            x = x + w
        end
        y = y + h
    end
end

hl.layout.register("larp", { recalculate = arrange })

M.look = { layout = "lua:larp", gaps_in = 12, gaps_out = 32 }
hl.workspace_rule({ workspace = M.workspace, layout = M.look.layout, gaps_in = M.look.gaps_in, gaps_out = M.look.gaps_out })

-- The transparency is foot's own (larp.sh): with window opacity on top, the sharp wallpaper would mix into
-- the blur behind the terminals.
hl.window_rule({
    name  = "larp-windows",
    match = { class = "^larp-" },

    opacity          = "1 override 1 override",
    no_initial_focus = true,
})

-- The last showcase window was closed by hand: end larp mode properly (wallpaper, workspace).
hl.on("window.close", function(win)
    if not (win and win.class and win.class:match("^larp%-")) then return end
    for _, w in ipairs(hl.get_windows()) do
        if w.address ~= win.address and w.class:match("^larp%-") then return end
    end
    hl.exec_cmd("~/.config/scripts/larp.sh closed")
end)

return M
