pragma Singleton

import QtQuick
import Quickshell
import Quickshell.Io

// Lead projects: plan steps landed and where the step in work stands, from ~/.local/state/agentic/leads.json,
// which `lead` writes whenever it counts a plan (`lead now`, `lead total`, `lead status`, a landing). Projects
// with no news for a day don't show.
Singleton {
    id: root

    property var list: []

    readonly property string tooltip: list.map(l => l.name + " · " + l.landed + " of " + l.total + " steps"
        + (l.now ? "\n   " + l.now.slice(0, 90) : "")).join("\n")

    function parse() {
        try {
            const j = JSON.parse(file.text()), now = Date.now() / 1000
            list = Object.keys(j).filter(k => now - (j[k].at || 0) < 86400)
                .map(k => ({ name: k, landed: j[k].landed, total: j[k].total, now: j[k].now || "" }))
        } catch (e) {
            list = []
        }
    }

    FileView {
        id: file
        path: (Quickshell.env("XDG_STATE_HOME") || Quickshell.env("HOME") + "/.local/state") + "/agentic/leads.json"
        watchChanges: true
        printErrors: false
        onFileChanged: reload()
        onLoaded: root.parse()
        onLoadFailed: root.list = []
    }

    // lead replaces the file atomically, which a file watch can miss.
    Timer {
        interval: 30000
        running: true
        repeat: true
        onTriggered: file.reload()
    }
}
