pragma Singleton

import QtQuick
import Quickshell
import Quickshell.Hyprland

// Larp mode (scripts/larp.sh): true while a screen shows the showcase workspace. The shell then leaves out what
// a screenshot shouldn't give away: deadlines, the Claude items, notification popups. Nothing is stored, so
// switching to another workspace or ending larp mode brings everything back.
Singleton {
    readonly property bool on: Hyprland.monitors.values.some(m => m.activeWorkspace?.name === "larp")
}
