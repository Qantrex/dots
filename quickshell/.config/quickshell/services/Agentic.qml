pragma Singleton

import QtQuick
import Quickshell
import Quickshell.Io

// Whether the theme root-agentic is on: it renders agentic.json (theme/themes/root-agentic/templates/),
// which turns on the thread dots on workspaces (ClaudeWorkspaces) and the launcher's Claude mode. Every other
// theme keeps the shell it had. The bar's agent item (bar/AgentItem.qml) shows in every theme and on every machine.
// The agent panel with its chat tabs and request cards was removed on 2026-11-29: the owner answers in
// the terminal, and clicks go there through `dock show --focus`.
Singleton {
    id: root

    // The desktop PC is left out for now.
    readonly property bool enabled: conf.loaded && cfg.enabled === true && Host.isLaptop
    readonly property string bin: cfg.bin || Host.home + "/.local/bin"

    // A thread's state as the session hook last wrote it (every 2 s).
    function stateOf(name) {
        const t = ClaudeThreads.list.find(x => x.name === name);
        return t ? t.state || "" : "";
    }

    // Switch my terminal on tmux "main" to that session (main, a thread, a pane) and bring it to the front.
    function show(to) {
        Quickshell.execDetached([bin + "/dock", "show", "--focus", to || "main"]);
    }

    // root and root-agentic share every colour, so nothing else tells a theme change.
    Connections {
        target: Theme
        function onReloaded() { conf.reload(); }
    }

    FileView {
        id: conf
        path: Quickshell.env("QS_AGENTIC_CONF") || Host.home + "/dotfiles/theme/current/agentic.json"
        blockLoading: true
        printErrors: false
        property bool loaded: false
        onLoaded: loaded = true
        onLoadFailed: loaded = false
        JsonAdapter {
            id: cfg
            property bool enabled: false
            property string bin: ""
        }
    }

    IpcHandler {
        target: "agentic"
        function refresh(): void { conf.reload(); }
        // on or off. `agentic-shell snapshot` reads this.
        function status(): string { return root.enabled ? "on" : "off"; }
    }
}
