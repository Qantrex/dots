#!/usr/bin/env bash
# Larp mode (SUPER+SHIFT+L, "Larp mode" in the launcher): the r/unixporn showcase on its own workspace.
#   larp.sh [toggle]   on when it is off, off when it is on
#   larp.sh on|off|status
#   larp.sh closed     from lua/larp.lua: the last showcase window was closed by hand
#
# The layout, gaps and transparency are rules for that workspace and its windows (hypr/lua/larp.lua). The only
# thing changed for the whole desktop is the wallpaper: hyprpaper is told directly, and the pictures from
# before are kept in $state until `off` puts them back. ~/.cache/wallpaper/last is never written.
#
# LARP_WS=11 opens it silently on that workspace instead: no focus change, no wallpaper (for testing).

set -u
here=$(dirname "$(readlink -f "$0")")
run=${XDG_RUNTIME_DIR:-/tmp}
state=$run/larp-mode
wallpaper=${LARP_WALLPAPER:-$HOME/Pictures/Wallpapers/arch-hoodie-girl-mono.png}
ws=${LARP_WS:-name:larp}

# One at a time; a second press while the first still works is dropped.
exec 9>"$run/larp-mode.lock"
flock -n 9 || exit 0

dsp() { hyprctl dispatch "$1" >/dev/null; }
windows() { hyprctl clients -j | jq -r '.[] | select(.class | startswith("larp-")) | .address'; }
current() { hyprctl activeworkspace -j | jq -r .name; }
pictures() { hyprctl hyprpaper listactive | grep -v '^AGENT: ' | grep ': /'; }   # "<monitor>: <file>"
started=0
is_on() { [[ -e $state || -n $(windows) ]]; }

# pane <name> <program> [args]: one showcase window, skipped when the program isn't installed. The program
# starts a second later, when all windows are there: cbonsai and tty-clock don't follow a resize.
pane() {
    local name=$1 opts="-o colors-dark.alpha=0.5 -o colors-dark.blur=yes "; shift
    # asciiquarium paints its water in the terminal's colour 0, a grey in this theme: black fits the rest.
    [[ $1 == asciiquarium ]] && opts+="-o colors-dark.regular0=000000 -o colors-dark.alpha-mode=matching "
    # These need more rows than the normal font size leaves them (btop at least 18).
    case $name in fetch|btop) opts+="--font=monospace:size=7.5 " ;; toy) opts+="--font=monospace:size=9 " ;; esac
    command -v "$1" >/dev/null || return 0
    started=$((started + 1))
    dsp "hl.dsp.exec_cmd([[foot --app-id=larp-$name --title=$name $opts sh -c 'sleep 1; exec \"\$@\"' sh ${*@Q}]], { workspace = \"$ws silent\" })"
}

on() {
    if [[ -z ${LARP_WS:-} ]]; then
        { echo "workspace $(current)"; pictures; } >"$state"
        if [[ -f $wallpaper ]]; then
            pictures | while IFS= read -r line; do
                hyprctl hyprpaper wallpaper "${line%%: *},$wallpaper" >/dev/null
            done
        fi
        dsp 'hl.dsp.focus({ workspace = "name:larp" })'
    fi
    pane fetch  sh -c "fastfetch -c '$here/larp/fastfetch.jsonc'; printf '\\033[?25l'; exec sleep infinity"
    pane clock  tty-clock -c -C 7 -f '%a %d %b'
    pane bonsai cbonsai -l -i -w 20 -t 0.05 -k 8,8,7,15
    pane btop   btop -c "$here/larp/btop.conf" --themes-dir "$HOME/.config/btop/themes"
    if command -v asciiquarium >/dev/null; then pane toy asciiquarium; else pane toy pipes.sh -p 3 -R; fi
    pane cava   cava
    # All windows have to be there before the lock goes, or `off` right after would miss the late ones.
    local tries=30
    while (( tries-- > 0 && $(windows | wc -l) < started )); do sleep 0.1; done
}

off() {
    local a line back mon
    for a in $(windows); do dsp "hl.dsp.window.close({ window = \"address:$a\" })"; done
    [[ -e $state ]] || return 0
    # Only screens that still show the showcase picture: one you picked meanwhile stays.
    pictures | while IFS= read -r line; do
        mon=${line%%: *}
        [[ ${line#*: } == "$wallpaper" ]] || continue
        back=$(grep -F "$mon: " "$state" | head -1)
        [[ -n $back ]] && hyprctl hyprpaper wallpaper "$mon,${back#*: }" >/dev/null
    done
    back=$(sed -n 's/^workspace //p' "$state")
    if [[ $(current) == larp && -n $back && $back != larp ]]; then
        [[ $back =~ ^[0-9]+$ ]] || back="\"name:$back\""
        dsp "hl.dsp.focus({ workspace = $back })"
    fi
    rm -f "$state"
}

case ${1:-toggle} in
    toggle) if is_on; then off; else on; fi ;;
    on)     is_on || on ;;
    off)    off ;;
    closed) [[ -n $(windows) ]] || off ;;
    status) if is_on; then echo on; else echo off; fi ;;
    *)      sed -n '2,5p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
