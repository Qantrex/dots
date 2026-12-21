pragma Singleton

import QtQuick
import Quickshell
import Quickshell.Io

// What the main Claude chat's threads are doing, from ~/.cache/agentic-threads.json, which the session hook in
// ~/Projects/claude-config writes on every tool call of a thread and `thread watch` when one is stuck (code only).
// Entries without news for 2 h don't count as at work.
//   needing  state "needs you" (a dialog open in its window, a permission prompt, a needs or questions stop) that
//            began in the last 12 h; an older one is still open but listed apart (`atlas queue`), not counted:
//            left-open sessions from earlier days kept the bar at 7 (2026-12-09)
//   stuck    state "stuck" for less than 12 h: an API error, nothing new for 10 min, a hung command, stalled
//            background work. A lost connection counts after 15 min: until then the watch continues it by itself
// Silent threads (profile report: none) are left out of all that; only `list` and `live` have them (the launcher).
Singleton {
    id: root

    property var list: []
    readonly property var live: list.filter(t => Date.now() / 1000 - t.at < 7200 && t.state !== "idle")
    readonly property var shown: list.filter(t => !t.silent)
    readonly property int active: live.filter(t => !t.silent).length
    readonly property int working: live.filter(t => !t.silent).filter(t => t.state === "working").length
    readonly property int freshSeconds: 12 * 3600
    readonly property int reconnectSeconds: 15 * 60
    function age(t) { return Date.now() / 1000 - (t.since || t.at || 0) }
    readonly property var needing: shown.filter(t => t.state === "needs you" && age(t) < freshSeconds)
    readonly property var stale: shown.filter(t => t.state === "needs you" && age(t) >= freshSeconds)
    readonly property var stuck: shown.filter(t => t.state === "stuck" && age(t) < freshSeconds
        && (t.signal !== "connection" || age(t) >= reconnectSeconds))
    readonly property string staleTooltip: stale.map(t => {
        const h = Math.round(age(t) / 3600)
        return t.name + " · " + (h < 48 ? h + " h" : Math.round(h / 24) + " d")
    }).join("\n")

    readonly property string tooltip: shown.filter(t => Date.now() / 1000 - t.at < 7200).map(t => {
        const mins = Math.max(0, Math.round((Date.now() / 1000 - t.since) / 60))
        return t.name + " · " + t.state + (t.state === "working" ? " for " + mins + " min" : "")
            + (t.detail ? "\n   " + t.detail.slice(0, 70) : "")
    }).join("\n")

    function parse() {
        try {
            const j = JSON.parse(file.text())
            list = Array.isArray(j) ? j : []
        } catch (e) {
            list = []
        }
    }

    FileView {
        id: file
        path: (Quickshell.env("XDG_CACHE_HOME") || Quickshell.env("HOME") + "/.cache") + "/agentic-threads.json"
        watchChanges: true
        printErrors: false
        onFileChanged: reload()
        onLoaded: root.parse()
        onLoadFailed: root.list = []
    }

    // The hook replaces the file atomically, which a file watch can miss.
    Timer {
        interval: 2000
        running: true
        repeat: true
        onTriggered: file.reload()
    }
}
