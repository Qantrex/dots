pragma Singleton

import QtQuick
import Quickshell
import Quickshell.Io

// The other machines (`thread peers`): their working threads and lead projects as the watch tick last fetched them
// into ~/.cache/agentic/peers.json, with the age of the answer, or since when one does not answer. Shown in the agent
// item's tooltip only: a click can't jump to a window on another machine, so they stay out of its count.
Singleton {
    id: root

    property var hosts: ({})
    property real now: Date.now() / 1000

    function clock(t) {
        const d = new Date(t * 1000);
        return String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
    }

    function line(h) {
        const label = h.label || "?";
        if (h.status === "error")
            return label + ": answers, but needs a dotfiles pull";
        if (h.status !== "ok" || !h.fetched || now - h.fetched > 900) {
            const since = h.down_since || h.tried;
            return label + " offline" + (since ? " since " + clock(since) : "")
                + (h.fetched ? ", last answer " + clock(h.fetched) : "");
        }
        const v = h.view || {}, out = [];
        (v.threads || []).filter(t => t.state !== "idle").forEach(t => out.push("   " + t.name + " " + t.state
            + (t.total ? ", step " + t.step + "/" + t.total : "") + (t.detail ? "\n      " + t.detail.slice(0, 80) : "")));
        Object.keys(v.leads || {}).forEach(k => {
            const l = v.leads[k];
            if (l.total && now - (l.at || 0) < 86400)
                out.push("   " + k + " · " + l.landed + " of " + l.total + " steps" + (l.now ? "\n      " + l.now.slice(0, 80) : ""));
        });
        return label + ", " + Math.floor((now - h.fetched) / 60) + " min ago" + (out.length ? "\n" + out.join("\n") : ": no thread running");
    }

    // offline for more than a day: left out, as `thread peers` does
    function gone(h) {
        return h.status === "offline" && now - (h.down_since || h.tried || 0) > 86400;
    }

    readonly property string tooltip: Object.keys(hosts).filter(k => !gone(hosts[k])).map(k => line(hosts[k])).join("\n")
    readonly property int working: Object.keys(hosts).reduce((n, k) => {
        const h = hosts[k];
        const fresh = h.status === "ok" && h.fetched && now - h.fetched <= 900;
        return n + (fresh ? (h.view && h.view.threads || []).filter(t => t.state === "working").length : 0);
    }, 0)

    function parse() {
        try {
            const j = JSON.parse(file.text());
            hosts = j && typeof j === "object" ? j : {};
        } catch (e) {
            hosts = {};
        }
    }

    FileView {
        id: file
        path: (Quickshell.env("XDG_CACHE_HOME") || Quickshell.env("HOME") + "/.cache") + "/agentic/peers.json"
        watchChanges: true
        printErrors: false
        onFileChanged: reload()
        onLoaded: root.parse()
        onLoadFailed: root.hosts = {}
    }

    // thread replaces the file atomically, which a file watch can miss; the ages move on with the clock.
    Timer {
        interval: 30000
        running: true
        repeat: true
        onTriggered: {
            root.now = Date.now() / 1000;
            file.reload();
        }
    }
}
