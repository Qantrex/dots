#!/usr/bin/env bash
# Password-protected folder, unlocked once per session (gocryptfs + Bitwarden).
#
# The files are stored encrypted in ~/.vault. Unlocking mounts them decrypted
# at ~/Vault, which only exists while the vault is open. It stays open until
# `vault lock` or shutdown; logging out alone doesn't close it, since lingering
# is on and user processes outlive the session.
#
# The vault's password is a random 256-bit key that lives only in the
# Bitwarden entry "Vault (gocryptfs)", together with the gocryptfs master key
# (recovery if gocryptfs.conf is ever lost). The entry has "Master password
# re-prompt" on, so rbw asks for the master password every time the key is
# read, even while rbw is unlocked. The key goes straight from rbw into
# gocryptfs; it is never shown, typed or put on the clipboard.
#
# Each machine has its own vault (nothing syncs it). They share the one key:
# on a machine without a vault, `vault init` makes one with the key already in
# the entry, so Bitwarden is only read, never written (rbw 1.15 can't add
# entries on Vaultwarden 1.37, doy/rbw#385). Recovery there is a copy of
# gocryptfs.conf in ~/.config/vault/, which opens only with that key.
#
# After `vault passwd` a machine's vault opens with a password typed into a
# password window instead (marker ~/.config/vault/typed). The Bitwarden key
# still opens it through the copy of the old gocryptfs.conf:
#   rbw get "Vault (gocryptfs)" | gocryptfs -passfile /dev/stdin \
#       -config ~/.config/vault/gocryptfs.conf ~/.vault ~/Vault
#
# Usage (`vault` is an alias for this script):
#   vault init     create this machine's vault (and the entry, if none yet)
#   vault [open]   unlock if needed
#   vault run <program> [args]
#                  unlock, then start a program whose home is ~/Vault/.home,
#                  so its settings, caches and history stay in the vault
#   vault start    unlock, then run ~/Vault/.start through `vault run` if the
#                  vault has one, else open ~/Vault in the file manager
#   vault passwd   open this machine's vault with a typed password from now
#                  on (asked in a password window), or change that password
#   vault lock     close it again
#   vault get      print locked/unlocked
#   vault status   print the bar's JSON (lock icon)

set -uo pipefail

readonly CIPHER=${VAULT_CIPHER:-$HOME/.vault}
readonly PLAIN=${VAULT_DIR:-$HOME/Vault}
readonly ENTRY=${VAULT_ENTRY:-"Vault (gocryptfs)"}
readonly CONFCOPY=${XDG_CONFIG_HOME:-$HOME/.config}/vault/gocryptfs.conf
readonly TYPED=${XDG_CONFIG_HOME:-$HOME/.config}/vault/typed
readonly RUNHOME=$PLAIN/.home
SELF=$(readlink -f "${BASH_SOURCE[0]}")
readonly SELF

# `rbw add` takes the entry through $VISUAL. init points that back at this
# script, which writes the prepared entry into rbw's temp file -- no editor,
# nothing on screen.
if [[ -n ${VAULT_RBW_ENTRY:-} ]]; then
    printf '%s\n' "$VAULT_RBW_ENTRY" >"${*: -1}"
    exit
fi

# To the terminal, or as a notification when there is none (keybind).
say() {
    if [[ -t 2 ]]; then
        echo "vault: $1" >&2
    else
        notify-send -a Vault -t 4000 "Vault" "$1" 2>/dev/null || true
    fi
}

is_open() { mountpoint -q "$PLAIN"; }

current() { if is_open; then echo unlocked; else echo locked; fi; }

icon_for() {
    case $1 in
        locked)   printf '󰌾' ;;   # lock
        unlocked) printf '󰿆' ;;   # lock-open-variant
    esac
}

refresh_bar() { qs ipc call bar refresh vault >/dev/null 2>&1 || true; }

status_json() {
    local s hint
    s=$(current)
    if [[ $s == locked ]]; then hint="Click: unlock and open"; else hint="Click: open\nRight-click: lock"; fi
    printf '{"text":"%s","alt":"%s","class":"%s","tooltip":"%s"}\n' \
        "$(icon_for "$s")" "$s" "$s" "Vault: ${s}\n\n${hint}"
}

init() {
    if [[ -e $CIPHER/gocryptfs.conf ]]; then
        say "already set up in $CIPHER"
        return 1
    fi
    if [[ -n $(ls -A "$CIPHER" 2>/dev/null) ]]; then
        say "$CIPHER exists and isn't empty"
        return 1
    fi
    local names
    if ! names=$(rbw list); then
        say "rbw isn't working (logged in? try 'rbw unlock')"
        return 1
    fi
    if grep -qxF "$ENTRY" <<<"$names"; then
        init_from_entry
        return
    fi

    local key mk
    key=$(head -c 32 /dev/urandom | base64 -w0 | tr -d '=')
    mkdir -p "$CIPHER" && chmod 700 "$CIPHER" || return 1
    if ! gocryptfs -init -q -passfile /dev/stdin "$CIPHER" <<<"$key" >/dev/null; then
        rmdir "$CIPHER" 2>/dev/null
        say "gocryptfs -init failed"
        return 1
    fi
    mk=$(gocryptfs-xray -dumpmasterkey "$CIPHER/gocryptfs.conf" <<<"$key" 2>/dev/null)

    # The vault is still empty, so on failure undo it rather than leave one
    # whose key was never saved anywhere.
    if [[ ! $mk =~ ^[0-9a-f-]{64,}$ ]] ||
        ! VAULT_RBW_ENTRY="$key"$'\n'"gocryptfs vault in ~/.vault, opened by ~/.config/scripts/vault.sh"$'\n'"Master key (recovery if gocryptfs.conf is lost): $mk" \
            VISUAL="$SELF" EDITOR="$SELF" rbw add "$ENTRY"; then
        rm -f "$CIPHER/gocryptfs.conf" "$CIPHER/gocryptfs.diriv"
        rmdir "$CIPHER"
        say "couldn't save the key to Bitwarden, so nothing was created"
        return 1
    fi
    say "created. Now open \"$ENTRY\" in the Bitwarden app, tick \"Master password re-prompt\", save, and run 'rbw sync'."
}

# The entry exists (another machine made it): a new vault with its key. rbw
# asks for the master password (re-prompt); the key goes straight into gocryptfs.
init_from_entry() {
    mkdir -p "$CIPHER" && chmod 700 "$CIPHER" || return 1
    rbw get "$ENTRY" | gocryptfs -init -q -passfile /dev/stdin "$CIPHER" >/dev/null 2>&1
    local st=("${PIPESTATUS[@]}")
    if (( st[0] != 0 || st[1] != 0 )) || [[ ! -e $CIPHER/gocryptfs.conf ]]; then
        rm -f "$CIPHER/gocryptfs.conf" "$CIPHER/gocryptfs.diriv"
        rmdir "$CIPHER" 2>/dev/null
        say "not created: Bitwarden didn't hand out the key, or gocryptfs -init failed"
        return 1
    fi
    mkdir -p "${CONFCOPY%/*}" && cp "$CIPHER/gocryptfs.conf" "$CONFCOPY"
    say "created with the key in \"$ENTRY\"; recovery copy of gocryptfs.conf in $CONFCOPY"
}

# A password from a pinentry window on stdout; fails when cancelled or empty.
# $1 the window's text (no % or newlines), $2 "twice" to ask for it twice.
ask_pin() {
    local cmds out pin
    cmds="SETTITLE Vault\nSETDESC $1\nSETPROMPT Password:\n"
    [[ ${2:-} == twice ]] && cmds+="SETREPEAT Again:\nSETREPEATERROR The two didn't match\n"
    out=$(printf "${cmds}GETPIN\nBYE\n" | pinentry 2>/dev/null) || return 1
    pin=$(sed -n 's/^D //p' <<<"$out")
    [[ -n $pin ]] || return 1
    # pinentry sends %, CR and LF as %XX; everything else as typed.
    pin=${pin//\\/\\\\}
    printf '%b\n' "${pin//%/\\x}"
}

# The vault's password on stdout: typed, or the key from Bitwarden.
secret() {
    if [[ -e $TYPED ]]; then
        ask_pin "${1:-Unlock the vault}"
    else
        rbw get "$ENTRY"
    fi
}

passwd() {
    if [[ ! -e $CIPHER/gocryptfs.conf ]]; then
        say "no vault yet, run 'vault init' first"
        return 1
    fi
    local old new
    if ! old=$(secret "Current vault password"); then
        say "cancelled"
        return 1
    fi
    # Before the first switch: keep the config that the Bitwarden key opens.
    if [[ ! -e $TYPED && ! -e $CONFCOPY ]]; then
        mkdir -p "${CONFCOPY%/*}" && cp "$CIPHER/gocryptfs.conf" "$CONFCOPY" || return 1
    fi
    if ! new=$(ask_pin "New vault password (asked twice)" twice); then
        say "cancelled, nothing changed"
        return 1
    fi
    # logN 18: four times the default work per guess (about 0.5 s per unlock).
    if ! gocryptfs -passwd -q -scryptn 18 -passfile <(printf '%s\n' "$old") "$CIPHER" <<<"$new" >/dev/null 2>&1; then
        say "password not changed (wrong current password?)"
        return 1
    fi
    touch "$TYPED"
    say "changed. The vault now opens with this password; the Bitwarden key still opens it with $CONFCOPY"
}

unlock() {
    is_open && return 0
    if [[ ! -e $CIPHER/gocryptfs.conf ]]; then
        say "no vault yet, run 'vault init' first"
        return 1
    fi
    if [[ -n $(ls -A "$PLAIN" 2>/dev/null) ]]; then
        say "$PLAIN exists and isn't empty, move it away first"
        return 1
    fi

    mkdir -p "$PLAIN" || return 1
    secret | gocryptfs -q -passfile /dev/stdin "$CIPHER" "$PLAIN" 2>/dev/null
    local st=("${PIPESTATUS[@]}")
    if (( st[0] != 0 || st[1] != 0 )); then
        rmdir "$PLAIN" 2>/dev/null
        if (( st[0] != 0 )) && [[ -e $TYPED ]]; then
            say "cancelled"
        elif (( st[0] != 0 )); then
            say "Bitwarden didn't hand out the key (cancelled, or wrong master password)"
        elif (( st[1] == 12 )) && [[ -e $TYPED ]]; then
            say "wrong password"
        elif (( st[1] == 12 )); then
            say "the key in \"$ENTRY\" doesn't open this vault"
        else
            say "not unlocked (gocryptfs exit ${st[1]})"
        fi
        return 1
    fi
    refresh_bar
    [[ -t 1 ]] && echo "vault: unlocked at $PLAIN"
    return 0
}

# A program started here keeps everything it writes under ~/Vault/.home:
# HOME and the XDG folders point there, Wine makes no menu entries or icons
# outside, sound streams carry no program name into WirePlumber's saved state
# where the program lets PULSE_PROP name them (Wine doesn't: the wireplumber
# package keeps no state for .exe streams at all),
# and `journal record` logs its windows without a title (VAULT_RUN=1).
run() {
    if (( $# == 0 )); then
        echo "usage: vault run <program> [args]" >&2
        return 2
    fi
    unlock || return 1
    # Programs that run as one instance per session (Lutris, most GTK apps)
    # would hand the start over to a copy running outside the vault.
    local pid
    for pid in $(pgrep -x "$(basename -- "$1" | head -c 15)"); do
        if ! tr '\0' '\n' <"/proc/$pid/environ" 2>/dev/null | grep -qx 'VAULT_RUN=1'; then
            say "${1##*/} is already running outside the vault, close it first"
            return 1
        fi
    done
    mkdir -p "$RUNHOME"/{.config,.local/share,.local/state,.cache} || return 1
    cd "$RUNHOME" || return 1
    env HOME="$RUNHOME" \
        XDG_CONFIG_HOME="$RUNHOME/.config" XDG_DATA_HOME="$RUNHOME/.local/share" \
        XDG_STATE_HOME="$RUNHOME/.local/state" XDG_CACHE_HOME="$RUNHOME/.cache" \
        __GL_SHADER_DISK_CACHE_PATH="$RUNHOME/.cache/nvidia" \
        HISTFILE="$RUNHOME/.local/state/shell_history" GTK_USE_PORTAL=0 \
        WINEDLLOVERRIDES="winemenubuilder.exe=d${WINEDLLOVERRIDES:+;$WINEDLLOVERRIDES}" \
        PULSE_PROP="application.name=Vault" PIPEWIRE_PROPS='{ application.name = "Vault" }' \
        VAULT_RUN=1 VAULT_REAL_HOME="$HOME" "$@"
}

start() {
    unlock || return 1
    if [[ -x $PLAIN/.start ]]; then
        run "$PLAIN/.start"
    else
        xdg-open "$PLAIN"
    fi
}

lock() {
    if ! is_open; then
        rmdir "$PLAIN" 2>/dev/null   # only if empty, i.e. our leftover mountpoint
        return 0
    fi
    if ! fusermount3 -u "$PLAIN" 2>/dev/null; then
        say "can't lock, something still uses $PLAIN (close its files and any terminal inside it)"
        return 1
    fi
    rmdir "$PLAIN"
    refresh_bar
    say "locked"
}

case "${1:-open}" in
    init)        init ;;
    open|unlock) unlock ;;
    run)         shift; run "$@" ;;
    passwd)      passwd ;;
    start)       start ;;
    lock)        lock ;;
    get)         current ;;
    status)      status_json ;;
    *)
        echo "usage: ${0##*/} {init|open|run <program>|start|passwd|lock|get|status}" >&2
        exit 2
        ;;
esac
