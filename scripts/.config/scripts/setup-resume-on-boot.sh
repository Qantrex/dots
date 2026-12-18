#!/usr/bin/env bash
# The system half of `resume-on-boot` (bin/): one boot without a password, into a locked desktop. Once per machine.
#
#   sudo ~/.config/scripts/setup-resume-on-boot.sh             install (safe to re-run)
#   ~/.config/scripts/setup-resume-on-boot.sh --dry-run        show what would change, change nothing
#   sudo ~/.config/scripts/setup-resume-on-boot.sh --undo      remove everything again
#
# How it works: `resume-on-boot arm` creates an empty file in /var/lib/resume-on-boot/arm (a folder of mine, so
# arming needs no sudo). At the next boot a root unit runs before greetd, deletes that file first, and only then
# writes a greetd config with an initial_session to /run, which is empty again after the next power-off.
# /etc/greetd/config.toml is never changed. When anything fails, greetd starts with that file as always.
#
# What root takes from the file: that it exists, belongs to me and is younger than 3 days. Never its content;
# user and command are fixed here. The command starts Hyprland locked (--locked-cmd): it stays locked when the
# locker is missing or dies. After a Hyprland crash its watchdog restarts it with --locked too (seen in its
# arguments; the lock state after such a restart is not measured). So arming replaces the password at the
# login screen by the same password at the lock screen. What it does add: the session runs behind that lock.

set -euo pipefail

prefix=${RESUME_PREFIX:-}                       # tests install into an empty folder instead of /
mode=apply
case "${1:-}" in
  "") ;;
  --dry-run) mode=dry ;;
  --undo) mode=undo ;;
  *) sed -n '2,6p' "$0"; exit 2 ;;
esac
if [[ $mode != dry && $EUID -ne 0 && -z $prefix ]]; then
  echo "Run it with sudo (or --dry-run to only look)." >&2
  exit 1
fi

user=${SUDO_USER:-$(id -un)}
[[ $user != root ]] || { echo "Run it with sudo from your own account, not as root." >&2; exit 1; }
[[ $user =~ ^[a-z_][a-z0-9_-]*$ ]] || { echo "unexpected user name: $user" >&2; exit 1; }
uid=$(id -u "$user")

readonly CFG=$prefix/etc/greetd/config.toml
readonly STATE=$prefix/var/lib/resume-on-boot
readonly RUN=$prefix/run/resume-on-boot
readonly HELPER=$prefix/usr/local/lib/resume-on-boot
readonly UNIT=$prefix/etc/systemd/system/resume-on-boot.service
readonly DROPIN=$prefix/etc/systemd/system/greetd.service.d/10-resume-on-boot.conf
# The one-time version of 2026-12-17, replaced by this.
readonly OLD_UNIT=$prefix/etc/systemd/system/greetd-autologin-revert.service
readonly OLD_WANT=$prefix/etc/systemd/system/graphical.target.wants/greetd-autologin-revert.service

HELPER_BODY='#!/bin/bash
# Root half of resume-on-boot, run once per boot before greetd. Written by setup-resume-on-boot.sh.
set -u
export PATH=/usr/bin
umask 022
flag='$STATE'/arm/flag
run='$RUN'
cfg='$CFG'
[[ -e $flag || -L $flag ]] || exit 0
kind=$(stat -c %F -- "$flag"); owner=$(stat -c %u -- "$flag"); made=$(stat -c %Y -- "$flag")
# Disarm before anything else, and on the disk: a crash or power cut from here on means a normal login.
rm -f -- "$flag"
[[ ! -e $flag && ! -L $flag ]] || { echo "could not remove the flag, no autologin"; exit 1; }
sync -f "${flag%/*}"
refuse() { echo "no autologin: $1"; rm -rf -- "$run"; exit 0; }
[[ $kind == regular* ]] || refuse "the flag is no plain file"
[[ $owner == '$uid' ]] || refuse "the flag belongs to uid $owner"
age=$(( $(date +%s) - made ))
(( age > -600 && age < 3 * 86400 )) || refuse "the flag is $age s old (3 days at most)"
[[ ! -e '$prefix'/run/greetd.run ]] || refuse "greetd already ran in this boot"
[[ -x /usr/bin/start-hyprland && -x /usr/bin/hyprlock ]] || refuse "start-hyprland or hyprlock is missing"
grep -q "^[[:space:]]*\[initial_session\]" "$cfg" && refuse "$cfg has its own initial_session"
rm -rf -- "$run"
mkdir -m 755 "$run" &&
  { cat "$cfg" && printf "\n[initial_session]\ncommand = \"%s\"\nuser = \"%s\"\n" \
      "/usr/bin/start-hyprland -- --locked-cmd /usr/bin/hyprlock" "'$user'"; } > "$run/greetd.toml" &&
  touch "$run/autologin" &&
  echo "GREETD_CONFIG=$run/greetd.toml" > "$run/greetd.env" || refuse "could not write $run"
echo "armed $age s ago: this boot logs '$user' in once, into a locked session"
'

UNIT_BODY="# One boot without a password, into a locked desktop, when \`resume-on-boot arm\` asked for it. setup-resume-on-boot.sh
[Unit]
Description=Log in once without a password, locked, if resume-on-boot is armed
Before=greetd.service
ConditionPathExists=$STATE/arm/flag

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$HELPER/boot-step
TimeoutStartSec=15

[Install]
WantedBy=graphical.target
"

DROPIN_BODY="# greetd reads its usual config, except in a boot that resume-on-boot was armed for. setup-resume-on-boot.sh
[Service]
Environment=GREETD_CONFIG=$CFG
EnvironmentFile=-$RUN/greetd.env
ExecStart=
ExecStart=greetd --config \${GREETD_CONFIG}
ExecStartPost=-/usr/bin/rm -f $RUN/greetd.env
"

put() {  # put <file> <mode> <content>
  local file=$1 perm=$2 body=$3
  if [[ -f $file && "$(cat "$file"; echo x)" == "${body}x" && $(stat -c %a "$file") == "$perm" ]]; then
    echo "ok       $file"
  elif [[ $mode == dry ]]; then
    echo "would write $file:"; printf '%s' "$body" | sed 's/^/    /'
  else
    install -d -m 755 "$(dirname "$file")"
    printf '%s' "$body" > "$file.tmp" && chmod "$perm" "$file.tmp" && mv -f "$file.tmp" "$file"
    echo "wrote    $file"
  fi
}

drop() {  # drop <file>
  [[ -e $1 || -L $1 ]] || return 0
  if [[ $mode == dry ]]; then echo "would remove $1"; else rm -f -- "$1"; echo "removed  $1"; fi
}

ctl() { if [[ $mode == dry || -n $prefix ]]; then echo "would run: systemctl $*"; else systemctl "$@"; fi; }

if [[ $mode == undo ]]; then
  ctl disable resume-on-boot.service || true
  drop "$STATE/arm/flag"; drop "$DROPIN"; drop "$UNIT"; drop "$HELPER/boot-step"
  rmdir "$STATE/arm" "$STATE" "$HELPER" "$(dirname "$DROPIN")" 2>/dev/null || true
  ctl daemon-reload
  echo "Undone. greetd uses $CFG as before."
  exit 0
fi

[[ -f $CFG ]] || { echo "no $CFG: this machine doesn't use greetd" >&2; exit 1; }
# Stop before the first change when this isn't the greetd setup the drop-in was written for.
if [[ -z $prefix ]]; then
  grep -qxF 'ExecStart=greetd' /usr/lib/systemd/system/greetd.service ||
    { echo "greetd.service starts differently than expected, nothing changed" >&2; exit 1; }
fi
if grep -q '^[[:space:]]*\[initial_session\]' "$CFG"; then
  echo "$CFG has an [initial_session], so this machine logs in by itself already; nothing changed" >&2
  exit 1
fi

put "$HELPER/boot-step" 755 "$HELPER_BODY"
put "$UNIT" 644 "$UNIT_BODY"
put "$DROPIN" 644 "$DROPIN_BODY"
drop "$OLD_WANT"; drop "$OLD_UNIT"
if [[ $mode == dry ]]; then
  [[ -d $STATE/arm ]] && echo "ok       $STATE/arm" || echo "would create $STATE (root) and $STATE/arm ($user)"
else
  install -d -m 755 "$STATE"
  if [[ -n $prefix ]]; then install -d -m 700 "$STATE/arm"
  else install -d -m 700 -o "$user" -g "$(id -gn "$user")" "$STATE/arm"; fi
  echo "ok       $STATE/arm ($user)"
fi
ctl daemon-reload
ctl enable resume-on-boot.service

if [[ $mode == dry ]]; then echo "Dry run: nothing changed."; exit 0; fi
if [[ -z $prefix ]]; then
  # greetd itself is not restarted (that would end the running session); the drop-in counts from the next boot.
  if ! systemd-analyze verify "$UNIT" /usr/lib/systemd/system/greetd.service; then
    echo "systemd found a problem in the units above; taking it all back" >&2
    "$0" --undo
    exit 1
  fi
  echo
  echo "check:"
  printf '  unit             = %s\n' "$(systemctl is-enabled resume-on-boot.service)"
  printf '  greetd will run  = %s\n' "$(systemctl show -p ExecStart --value greetd.service | grep -o 'argv\[\]=[^;]*' | tail -1)"
fi
echo "Done. Nothing is armed; \`resume-on-boot arm \"<plan>\"\` does that, without sudo."
