pragma Singleton

import QtQuick
import Quickshell
import Quickshell.Io

// What the main Claude chat's threads are doing, from ~/.cache/agentic-threads.json, which the session hook in
// ~/Projects/claude-config writes on every tool call of a thread (code only). Stale entries (no news for 2 h)
// don't count. A thread needs me while its state is "needs you" (a dialog open in its window, a permission prompt,
// a needs or questions stop) and that began in the last 12 h; an older one is still open but listed apart
// (`atlas queue`), not counted: left-open sessions from earlier days kept the bar at 7 (2026-12-09).
Singleton {
    id: root

    property var list: []
    readonly property var live: list.filter(t => Date.now() / 1000 - t.at < 7200 && t.state !== "idle")
    readonly property int working: live.filter(t => t.state === "working").length
    readonly property int freshSeconds: 12 * 3600
    function age(t) { return Date.now() / 1000 - (t.since || t.at || 0) }
    function isThread(name) { return list.some(t => t.name === name) }
    readonly property var needing: list.filter(t => t.state === "needs you" && age(t) < freshSeconds)
    readonly property var stale: list.filter(t => t.state === "needs you" && age(t) >= freshSeconds)
    readonly property bool needsMe: needing.length > 0
    readonly property string first: (needing[0] || live[0] || {}).name || "main"
    readonly property string staleTooltip: stale.map(t => {
        const h = Math.round(age(t) / 3600)
        return t.name + " · " + (h < 48 ? h + " h" : Math.round(h / 24) + " d")
    }).join("\n")

    readonly property string tooltip: list.filter(t => Date.now() / 1000 - t.at < 7200).map(t => {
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
