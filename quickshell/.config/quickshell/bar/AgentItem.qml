import QtQuick
import Quickshell
import qs.services
import qs.components

// The one agent item of theme root-agentic, in place of the three Claude items (waiting, threads, usage):
// what needs me (sessions waiting for me, threads that need me) as a gold count, else how many threads
// are at work, and the plan usage from 70 %.
// Click: my terminal on tmux main shows the session that needs me first (or the main chat, `dock show
// --focus`); middle: the session that waited longest, in its own terminal; right: dismiss the "waiting" marks, as the old item did.
BarItem {
    id: root
    hpad: 6
    spacing: 4

    // What needs me, each once: {name, target} (target: a tmux pane or a thread's name, for `dock show`).
    readonly property var needs: {
        const seen = [], out = [];
        const add = (n, t) => { if (n && seen.indexOf(n) < 0) { seen.push(n); out.push({ name: n, target: t }); } };
        ClaudeWaiting.list.forEach(s => add(s.name, s.pane || (s.name === "main-chat" ? "main" : s.name)));
        ClaudeThreads.live.filter(t => t.state === "needs you").forEach(t => add(t.name, t.name));
        return out;
    }
    readonly property int working: ClaudeThreads.working
    readonly property bool active: needs.length > 0 || ClaudeThreads.live.length > 0 || ClaudeUsage.high
    readonly property string first: needs.length > 0 ? needs[0].target : "main"
    readonly property color tint: needs.length > 0 ? Theme.gold : (working > 0 ? Theme.fg : Theme.fgMuted)

    visible: Agentic.enabled && active
    tip: {
        const parts = [];
        if (needs.length > 0) parts.push("Needs you: " + needs.map(n => n.name).join(", "));
        if (ClaudeThreads.tooltip !== "") parts.push("Threads\n" + ClaudeThreads.tooltip);
        if (ClaudeLeads.tooltip !== "") parts.push("Projects\n" + ClaudeLeads.tooltip);
        if (ClaudeUsage.high) parts.push("Usage\n" + ClaudeUsage.tooltip);
        parts.push("Click: show it in my terminal · middle: its own terminal · right: dismiss waiting");
        return parts.join("\n\n");
    }

    onLeftClicked: Agentic.show(first)
    onMiddleClicked: Quickshell.execDetached([Host.home + "/.config/scripts/claude-jump.sh", "--first"])
    onRightClicked: Quickshell.execDetached([Host.home + "/.config/scripts/claude-jump.sh", "--clear"])

    Glyph { anchors.verticalCenter: parent.verticalCenter; text: "󰚩"; color: root.tint }
    Label {
        anchors.verticalCenter: parent.verticalCenter
        readonly property int n: root.needs.length > 0 ? root.needs.length : root.working
        visible: n > 0
        text: String(n)
        color: root.tint
        size: Theme.fontSmall
        bold: true
    }
    Label {
        anchors.verticalCenter: parent.verticalCenter
        visible: ClaudeUsage.high
        text: Math.round(ClaudeUsage.peak) + "%"
        color: ClaudeUsage.peak >= 90 ? Theme.love : Theme.gold
        size: Theme.fontSmall
        bold: true
    }
}
