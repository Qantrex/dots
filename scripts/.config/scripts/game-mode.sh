#!/usr/bin/env bash
# Hyprland effects off and background jobs aside while a game runs, back when it ends.
#
# Called by gamemode (~/.config/gamemode.ini, [custom] start/end), so every game
# started with `gamemoderun` gets it. Blur, glow and animations cost GPU time
# that the game wants, and the glow around a fullscreen game is wasted anyway.
# `on` saves the current values first and `off` puts exactly those back, so a
# theme with other settings, or a change made since login, survives a game.
# Jobs in tmux (Claude threads, simulations, builds) keep to half the processor
# meanwhile, see jobs-aside.py.
# Nested games (two gamemode clients) only start/end once: gamemode runs the
# hooks for the first client in and the last one out.
#
# Usage:
#   game-mode.sh on    save the current values, turn the effects off, jobs aside
#   game-mode.sh off   restore the saved values, jobs back on every core

set -euo pipefail

STATE="${XDG_RUNTIME_DIR:-/tmp}/game-mode.state"
OPTIONS=(animations:enabled decoration:blur:enabled decoration:glow:enabled)

case ${1:-} in
    on|off) "$(dirname "$(readlink -f "$0")")/jobs-aside.py" "$1" || echo "game-mode: jobs-aside failed" >&2 ;;
esac

# gamemode runs the hooks from its own daemon, which may lack the Hyprland socket
# variable when it was started before the session exported it.
if [[ -z ${HYPRLAND_INSTANCE_SIGNATURE:-} ]]; then
    sig=$(ls -t "${XDG_RUNTIME_DIR:-/run/user/$UID}/hypr" 2>/dev/null | head -1)
    [[ -n $sig ]] || { echo "game-mode: Hyprland not running" >&2; exit 0; }
    export HYPRLAND_INSTANCE_SIGNATURE=$sig
fi

# "decoration:blur:enabled" + true -> hl.config({ decoration = { blur = { enabled = true } } })
lua_for() {
    local path=$1 value=$2 open="" close="" part
    IFS=: read -ra parts <<<"$path"
    for part in "${parts[@]:0:${#parts[@]}-1}"; do
        open+="$part = { "
        close+=" }"
    done
    printf 'hl.config({ %s%s = %s%s })' "$open" "${parts[-1]}" "$value" "$close"
}

apply() {   # apply <option> <true|false>
    local out
    out=$(hyprctl eval "$(lua_for "$1" "$2")" 2>&1)
    [[ $out == ok ]] || echo "game-mode: $1=$2 failed: $out" >&2
}

case ${1:-} in
    on)
        # A second `on` without an `off` (a crash) must not save the "off" values.
        if [[ ! -f $STATE ]]; then
            : >"$STATE"
            for o in "${OPTIONS[@]}"; do
                v=$(hyprctl -j getoption "$o" | jq -r '.bool // .int')
                [[ $v == 1 ]] && v=true
                [[ $v == 0 ]] && v=false
                echo "$o $v" >>"$STATE"
            done
        fi
        for o in "${OPTIONS[@]}"; do apply "$o" false; done
        ;;
    off)
        [[ -f $STATE ]] || exit 0
        while read -r o v; do apply "$o" "$v"; done <"$STATE"
        rm -f "$STATE"
        ;;
    *)
        echo "usage: game-mode.sh on|off" >&2
        exit 2
        ;;
esac
