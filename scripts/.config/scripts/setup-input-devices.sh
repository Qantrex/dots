#!/usr/bin/env bash
# One-time root setup for the desk input devices: udev rules from udev/ next to this script.
#
#   sudo ~/.config/scripts/setup-input-devices.sh             install or update
#   sudo ~/.config/scripts/setup-input-devices.sh --dry-run   show what would change
#   sudo ~/.config/scripts/setup-input-devices.sh --undo      remove
#
#   70-keychron-via.rules  Keychron Q1 raw HID for `q1` and Keychron Launcher (Chrome)
#   70-atk-hub.rules       ATK mouse for ATK Hub (Chrome)
#
# Safe to run again: unchanged rules are left alone. A device that is already plugged in gets the new
# permissions from the udevadm trigger; replugging it works too.

set -euo pipefail

readonly SRC="$(dirname "$(readlink -f "$0")")/udev"
readonly DST=/etc/udev/rules.d
dry=0; undo=0
case "${1:-}" in
    --dry-run) dry=1 ;;
    --undo) undo=1 ;;
    "") ;;
    *) echo "usage: ${0##*/} [--dry-run|--undo]" >&2; exit 2 ;;
esac
((dry)) || [[ $EUID -eq 0 ]] || { echo "setup-input-devices: run with sudo" >&2; exit 1; }

changed=0
for f in "$SRC"/*.rules; do
    dst=$DST/$(basename "$f")
    if ((undo)); then
        [[ -e $dst ]] || continue
        echo "remove $dst"; ((dry)) || rm -f "$dst"; changed=1
    elif cmp -s "$f" "$dst"; then
        echo "ok     $dst"
    else
        echo "write  $dst"; ((dry)) || install -m 0644 -o root -g root "$f" "$dst"; changed=1
    fi
done

if ((changed && !dry)); then
    udevadm control --reload-rules
    udevadm trigger --subsystem-match=hidraw --action=change
    udevadm trigger --subsystem-match=usb --attr-match=idVendor=3434 --action=add
    udevadm trigger --subsystem-match=usb --attr-match=idVendor=373b --action=add
    echo "udev rules reloaded"
fi
