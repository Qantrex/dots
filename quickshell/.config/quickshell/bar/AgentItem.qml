import QtQuick
import Quickshell
import qs.services
import qs.components

// The Claude threads in the bar (owner's pick of four drafts, 2026-12-22). All is well: a grey robot and how many
// threads work. Otherwise the names of the threads that need a look take its place: a rose name with a warning
// triangle is stuck, a gold one with a robot waits for me. Two names at most, then "+N".
// A chat that is no thread (the main chat, one I opened myself) is gold only while it asks something; one that has
// just finished its answer is listed on hover. Silent threads (profile report: none) never show here.
// Click on a name: my terminal on tmux main shows that thread (`dock show --focus`); on the robot: the main chat.
// Middle: the session in its own terminal; right: dismiss the "waiting" marks of the other chats.
Row {
    id: root

    readonly property int maxNames: 2

    // What needs a look, each once: {name, target, id, stuck, since, why}. target: a tmux pane or a thread's name,
    // for `dock show`. Stuck ones first, then the one that has waited longest.
    readonly property var hot: {
        const byAge = (a, b) => (a.since || 0) - (b.since || 0);
        const item = (t, stuck) => ({ name: t.name, target: t.pane || t.name, id: t.id || "", stuck: stuck,
                                      since: t.since, why: t.detail || t.why || "" });
        const waits = ClaudeThreads.needing.map(t => item(t, false)).concat(ClaudeWaiting.asking.map(s => item(s, false)));
        return ClaudeThreads.stuck.slice().sort(byAge).map(t => item(t, true)).concat(waits.sort(byAge));
    }
    readonly property int shown: Math.min(hot.length, maxNames)

    readonly property string overview: {
        const parts = [];
        if (ClaudeThreads.tooltip !== "") parts.push("Threads\n" + ClaudeThreads.tooltip);
        if (ClaudeThreads.staleTooltip !== "") parts.push("Still open from before (atlas queue)\n" + ClaudeThreads.staleTooltip);
        if (ClaudeWaiting.finishedTooltip !== "") parts.push("Finished answering\n" + ClaudeWaiting.finishedTooltip);
        if (ClaudeLeads.tooltip !== "") parts.push("Projects\n" + ClaudeLeads.tooltip);
        if (ClaudePeers.tooltip !== "") parts.push("Other machines\n" + ClaudePeers.tooltip);
        return parts.join("\n\n");
    }

    function line(h) {
        const mins = Math.max(0, Math.round((Date.now() / 1000 - (h.since || 0)) / 60));
        return h.name + (h.stuck ? " is stuck" : " waits for you") + " · "
            + (mins < 1 ? "just now" : mins < 120 ? mins + " min" : Math.round(mins / 60) + " h")
            + (h.why ? "\n   " + h.why.slice(0, 120) : "");
    }
    // The session id, for its own terminal: a waiting thread is in the waiting list too.
    function jump(h) {
        const id = h.id || (ClaudeWaiting.list.find(s => s.name === h.name) || {}).id || "";
        if (id) Quickshell.execDetached([Host.home + "/.config/scripts/claude-jump.sh", id]);
        else Agentic.show(h.target);
    }
    function dismiss() { Quickshell.execDetached([Host.home + "/.config/scripts/claude-jump.sh", "--clear"]); }

    anchors.verticalCenter: parent ? parent.verticalCenter : undefined
    visible: hot.length > 0 || calm.on

    BarItem {
        id: calm
        readonly property bool on: root.hot.length === 0 && (ClaudeThreads.live.length > 0
            || ClaudeWaiting.finished.length > 0 || ClaudePeers.working > 0)
        visible: on
        hpad: 6
        spacing: 4
        tip: [root.overview, "Click: the main chat · right: dismiss finished answers"].filter(x => x).join("\n\n")
        onLeftClicked: Agentic.show("main")
        onMiddleClicked: Quickshell.execDetached([Host.home + "/.config/scripts/claude-jump.sh", "--first"])
        onRightClicked: root.dismiss()

        Glyph { anchors.verticalCenter: parent.verticalCenter; text: "󰚩"; color: Theme.fgMuted }
        Label {
            anchors.verticalCenter: parent.verticalCenter
            visible: ClaudeThreads.working > 0
            text: String(ClaudeThreads.working)
            color: Theme.fgMuted
            size: Theme.fontSmall
            bold: true
        }
    }

    // By index, not by the list itself: the list is new every 2 s, and rebuilt items would lose their hover.
    Repeater {
        model: root.shown
        delegate: BarItem {
            id: chip
            required property int index
            readonly property var h: root.hot[index] ?? ({ name: "", target: "main", stuck: false })
            readonly property color tint: h.stuck ? Theme.love : Theme.gold
            hpad: 6
            spacing: 7
            tip: [root.line(h), root.overview, "Click: show it in my terminal · middle: its own terminal"].filter(x => x).join("\n\n")
            onLeftClicked: Agentic.show(h.target)
            onMiddleClicked: root.jump(h)
            onRightClicked: root.dismiss()

            Glyph { anchors.verticalCenter: parent.verticalCenter; text: chip.h.stuck ? "󰀦" : "󰚩"; color: chip.tint }
            Label {
                anchors.verticalCenter: parent.verticalCenter
                text: chip.h.name.length > 20 ? chip.h.name.slice(0, 19) + "…" : chip.h.name
                color: chip.tint
                size: Theme.fontSmall + 1
                bold: true
            }
        }
    }

    BarItem {
        id: more
        readonly property var rest: root.hot.slice(root.maxNames)
        visible: rest.length > 0
        hpad: 6
        tip: rest.map(root.line).join("\n") + "\n\nClick: show the first of them in my terminal"
        onLeftClicked: Agentic.show(rest[0].target)
        Label {
            anchors.verticalCenter: parent.verticalCenter
            text: "+" + more.rest.length
            color: more.rest.some(h => h.stuck) ? Theme.love : Theme.gold
            size: Theme.fontSmall + 1
            bold: true
        }
    }
}
