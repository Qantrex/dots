#!/usr/bin/env bash
# Idle handling for Hyprland (swayidle). Started once from autostart.lua.
#
#   4:30   dim to 10%                (any input restores the old brightness)
#   5:00   lock                      (agentic-lock: the Quickshell lock in root-agentic,
#                                     hyprlock in every other theme and as its fallback)
#   5:30   screen off                (OLED: a static lock screen must not stay lit)
#   15:00  suspend                   only on battery, and not while media plays; checked again every
#                                     5 minutes until there is input
#
# The desktop (bauarch-pc) never suspends from here: it is the AI node, and
# only pc-guard or an armed `night on --from` may put it to sleep (Homelab/AI-Node.md). Before 2026-11-04 the
# battery check below read "no AC adapter" as "on battery", so the PC suspended
# after 15 idle minutes, even in the middle of an Ollama request. On the PC:
#   5:00   `away --idle`              lock + quiet mode (pc-quiet); while tv-stream shows something on the TV
#                                     only once that has been paused for 5 minutes: the lock covers the TV too
#   5:30   screens off               (not the virtual ones: AGENT for Claude's Chrome, TV for tv-stream)
# The PC keeps hyprlock until the Quickshell lock has passed its check there: the check writes
# ~/.local/state/agentic/lock-checked, and from then on `away` and the lock event use agentic-lock
# (agentic-os.md, stage 3). `away` runs in the background like the laptop's lock: it waits for the unlock,
# and with -w that held swayidle up, so the screens stayed lit for as long as the PC was locked (seen on
# 2026-11-20: locked for three hours, both screens on).
#
# Anything that inhibits idle -- a video playing in Firefox or mpv -- holds all
# of it off. Suspending for any reason (lid, idle, menu) locks first.
#
# Locking never holds swayidle up (2026-11-19). With -w swayidle waits for every command, and the lock
# runs until I unlock: while locked the screen never went off, the steps that came due meanwhile (screen
# off, the 15-minute suspend) all ran right after the unlock, and a lock asked for by before-sleep only
# started after before-sleep had ended, so the laptop went to sleep while the lock was still being built
# and on resume hyprlock took over from it (the "flash", 23:16). Now the lock runs in the background, and
# before-sleep starts it itself and waits until it is up. -w stays: it makes swayidle wait for that.
#
# The old one-liner (`swayidle -w timeout 300 hyprlock ...`) only locked: it
# had no screen-off step, so the lock screen stayed lit on the OLED panel
# indefinitely, and nothing ever suspended on idle.
#
# Usage:
#   idle.sh           start swayidle (autostart)
#   idle.sh suspend   the 15-minute step: suspend once on battery with nothing playing, looking again every
#                     5 minutes (2026-12-22: it looked once, so a charger pulled or music ending later left the
#                     laptop on until it was empty)
#   idle.sh suspend-stop   input came: that step ends
#   idle.sh lock      the PC's 5-minute step (see above); lock-stop: input came, it no longer waits
#   idle.sh screens-off    every real screen off
#   idle.sh before-sleep   lock and wait until the lock is up

set -uo pipefail

# swayidle runs with Hyprland's environment, which has no ~/.local/bin on PATH. agentic-lock does
# nothing when either lock is already up.
readonly LOCK="$HOME/.local/bin/agentic-lock"

dpms() { printf "hyprctl dispatch 'hl.dsp.dpms({ action = \"%s\" })' >/dev/null" "$1"; }

readonly WAITING="${XDG_RUNTIME_DIR:-/tmp}/idle-suspend.pid"
readonly LOCKING="${XDG_RUNTIME_DIR:-/tmp}/idle-lock.pid"
readonly POWER="${IDLE_POWER_DIR:-/sys/class/power_supply}"     # tests set these two
readonly RETRY="${IDLE_RETRY:-300}"

# End a waiting suspend or lock step, if one runs. The command line is checked, so a reused pid is never hit.
waiting_stop() {   # waiting_stop <pid file> <step>
    local pid
    pid=$(cat "$1" 2>/dev/null) || return 0
    rm -f "$1"
    [[ $pid =~ ^[0-9]+$ ]] && tr '\0' ' ' <"/proc/$pid/cmdline" 2>/dev/null | grep -q "idle\.sh $2 " && kill "$pid"
    return 0
}
suspend_stop() { waiting_stop "$WAITING" suspend; }

case "${1:-start}" in
    start)
        suspend_stop       # one left from the session before
        # A night the machine went down in: `night` ends it (profile back) whenever it runs, so also with status.
        [[ -e ${XDG_STATE_HOME:-$HOME/.local/state}/night/state.json ]] && "$HOME/.local/bin/night" status >/dev/null 2>&1
        if [[ ${IDLE_HOST:-$(cat /etc/hostname 2>/dev/null)} == bauarch-pc ]]; then
            pc_lock='pidof hyprlock >/dev/null || hyprlock &'
            pc_sleep='pidof hyprlock >/dev/null || hyprlock & sleep 1'
            if [[ -e ${XDG_STATE_HOME:-$HOME/.local/state}/agentic/lock-checked ]]; then
                pc_lock="$LOCK &"; pc_sleep="$0 before-sleep"
            fi
            exec swayidle -w \
                timeout 300 "$0 lock" resume "$0 lock-stop" \
                timeout 330 "$0 screens-off" resume "$(dpms on)" \
                before-sleep "$pc_sleep" \
                after-resume "$(dpms on)" \
                lock "$pc_lock"
        fi
        exec swayidle -w \
            timeout 270 'brightnessctl -q -s set 10%' resume 'brightnessctl -q -r' \
            timeout 300 "$LOCK &" \
            timeout 330 "$0 screens-off" resume "$(dpms on)" \
            timeout 900 "$0 suspend" resume "$0 suspend-stop" \
            before-sleep "$0 before-sleep" \
            after-resume "$(dpms on)" \
            lock "$LOCK &"
        ;;
    lock)
        waiting_stop "$LOCKING" lock
        (
            quiet=0
            while ((quiet < 10)); do
                timeout -k 2 10 "$HOME/.local/bin/tv-stream" playing
                case $? in
                    0) quiet=0 ;;
                    1 | 124 | 137) quiet=$((quiet + 1)) ;;   # paused, or no answer in time
                    *) break ;;   # the TV is off
                esac
                sleep "${IDLE_TV:-30}"
            done
            rm -f "$LOCKING"
            exec "$HOME/.local/bin/away" --idle   # no longer this script, so the unlock does not end it
        ) >/dev/null 2>&1 &
        echo $! >"$LOCKING"
        ;;
    lock-stop)
        waiting_stop "$LOCKING" lock
        ;;
    before-sleep)
        # Lock, then wait (at most 3 s) until the compositor has confirmed it: the Quickshell lock logs
        # "locked"; hyprlock (other themes, the fallback) says nothing, so its old second. Matching the
        # process first keeps an earlier lock's log from counting.
        "$LOCK" >/dev/null 2>&1 &
        log="${XDG_CACHE_HOME:-$HOME/.cache}/agentic/lock.log"
        end=$((SECONDS + 3))
        while ((SECONDS < end)); do
            if pgrep -u "$UID" -f "^qs -p $HOME/.config/quickshell/lock\$" >/dev/null &&
                grep -qF 'agentic-lock: locked' "$log" 2>/dev/null; then
                exit 0
            fi
            pidof hyprlock >/dev/null && { sleep 1; exit 0; }
            sleep 0.1
        done
        ;;
    suspend)
        # Only machines with a battery suspend on idle.
        compgen -G "$POWER/BAT*" >/dev/null || exit 0
        suspend_stop
        # In the background, with its pid written before this returns: swayidle -w runs suspend-stop only after that.
        # Only while swayidle runs: without it nothing would say that there is input again (logged out).
        while pgrep -u "$UID" -x swayidle >/dev/null; do
            if ! grep -qx 1 "$POWER"/A*/online 2>/dev/null && ! playerctl -a status 2>/dev/null | grep -qx Playing; then
                systemctl suspend
            fi
            sleep "$RETRY"
        done >/dev/null 2>&1 &
        echo $! >"$WAITING"
        ;;
    suspend-stop)
        suspend_stop
        ;;
    screens-off)
        # Not AGENT: Claude's Chrome draws there, and its screenshots stall while that screen is off.
        # Not TV: the picture tv-stream sends to the television.
        mapfile -t screens < <(hyprctl monitors -j 2>/dev/null | jq -r '.[].name | select(. != "AGENT" and . != "TV")' 2>/dev/null)
        if ((${#screens[@]})); then
            for s in "${screens[@]}"; do
                hyprctl dispatch "hl.dsp.dpms({ action = \"off\", monitor = \"$s\" })" >/dev/null
            done
        else
            eval "$(dpms off)"
        fi
        ;;
    *)
        echo "usage: ${0##*/} [lock|lock-stop|suspend|suspend-stop|screens-off|before-sleep]" >&2
        exit 2
        ;;
esac
