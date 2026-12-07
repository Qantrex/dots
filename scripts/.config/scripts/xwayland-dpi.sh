#!/usr/bin/env bash
# Tell X11 apps how big to draw, since Hyprland no longer stretches them.
#
# look.lua sets xwayland.force_zero_scaling, so X11 apps (Steam, Proton games)
# render at the monitor's real resolution instead of being drawn small and
# upscaled, which looked soft at scale 1.25. They then need their own scale:
# Chromium-based ones (Steam's UI) and GTK/Qt read Xft.dpi from the root window's
# RESOURCE_MANAGER, which is what `xrdb` sets. xprop does the same without xrdb.
# DPI = 96 x the largest monitor scale (1.25 -> 120 on the desktop, 2 -> 192 on
# the laptop). Apps read it when they start, so restart Steam after a change.
#
# Usage: xwayland-dpi.sh   (run at login from autostart.lua)

set -euo pipefail

scale=$(hyprctl -j monitors | jq '[.[].scale] | max')
dpi=$(awk -v s="$scale" 'BEGIN { printf "%d", 96 * s + 0.5 }')

# XWayland may still be starting at login; try for up to 10 s.
for _ in $(seq 10); do
    if xprop -root -format RESOURCE_MANAGER 8s -set RESOURCE_MANAGER "Xft.dpi:	$dpi
" 2>/dev/null; then
        exit 0
    fi
    sleep 1
done
echo "xwayland-dpi: could not set Xft.dpi (no XWayland?)" >&2
exit 1
