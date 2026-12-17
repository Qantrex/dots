#!/usr/bin/env bash
# The system half of a clean boot and shutdown log (the user half is session-close, in bin/).
#
#   sudo ~/.config/scripts/setup-clean-shutdown.sh             apply 1 and 2
#   sudo ~/.config/scripts/setup-clean-shutdown.sh --dry-run   show what would change, change nothing
#   sudo ~/.config/scripts/setup-clean-shutdown.sh --undo      remove the files again
#
# Safe to re-run: a file is only written when its content differs.
#
# 1. Services may bind to an address the machine doesn't have yet (net.ipv4.ip_nonlocal_bind).
#    sshd (and syncthing) listen only on the Tailscale address, which appears a few seconds after
#    tailscaled starts. Without this sshd fails twice at every boot ("Cannot assign requested address",
#    "Failed to start OpenSSH Daemon") until systemd's retry catches it, and syncthing logs bind errors.
#    With it they bind at once and take connections as soon as tailscale0 has the address.
# 2. NetworkManager's dispatcher stays running and stops after NetworkManager. It used to quit after a
#    few seconds idle and be started again over D-Bus for each event; at shutdown systemd starts no new
#    units, so the last events (tailscale0 and Wi-Fi going down) failed with "Activation request for
#    'org.freedesktop.nm_dispatcher' failed ... unit is invalid".

set -euo pipefail

readonly SYSCTL=/etc/sysctl.d/60-nonlocal-bind.conf
readonly DISP_DROPIN=/etc/systemd/system/NetworkManager-dispatcher.service.d/10-persist.conf
readonly NM_DROPIN=/etc/systemd/system/NetworkManager.service.d/10-dispatcher.conf

SYSCTL_BODY='# Bind to the Tailscale address before tailscale0 has it (sshd, syncthing). setup-clean-shutdown.sh
net.ipv4.ip_nonlocal_bind = 1
'
DISP_BODY='# Keep the dispatcher running, so events at shutdown still reach it. setup-clean-shutdown.sh
[Service]
ExecStart=
ExecStart=/usr/lib/nm-dispatcher --persist
'
NM_BODY='# Start the dispatcher with NetworkManager and stop it only after NetworkManager. setup-clean-shutdown.sh
[Unit]
Wants=NetworkManager-dispatcher.service
After=NetworkManager-dispatcher.service
'

mode=apply
case "${1:-}" in
  "") ;;
  --dry-run) mode=dry ;;
  --undo) mode=undo ;;
  *) sed -n '2,8p' "$0"; exit 2 ;;
esac

if [[ $mode != dry && $EUID -ne 0 ]]; then
  echo "Run it with sudo (or --dry-run to only look)." >&2
  exit 1
fi

changed=0

put() {  # put <file> <content>
  local file=$1 body=$2
  if [[ -f $file && "$(cat "$file")"$'\n' == "$body" ]]; then
    echo "ok       $file"
    return
  fi
  changed=1
  if [[ $mode == dry ]]; then
    echo "would write $file:"; printf '%s' "$body" | sed 's/^/    /'
  else
    install -d -m 755 "$(dirname "$file")"
    printf '%s' "$body" > "$file.tmp" && chmod 644 "$file.tmp" && mv "$file.tmp" "$file"
    echo "wrote    $file"
  fi
}

drop() {  # drop <file>
  local file=$1
  [[ -e $file ]] || { echo "absent   $file"; return; }
  changed=1
  rm -f "$file"; rmdir --ignore-fail-on-non-empty "$(dirname "$file")" 2>/dev/null || true
  echo "removed  $file"
}

if [[ $mode == undo ]]; then
  drop "$SYSCTL"; drop "$DISP_DROPIN"; drop "$NM_DROPIN"
  if (( changed )); then
    sysctl -q -w net.ipv4.ip_nonlocal_bind=0
    systemctl daemon-reload
    systemctl try-restart NetworkManager-dispatcher.service
  fi
  echo "Undone."
  exit 0
fi

put "$SYSCTL" "$SYSCTL_BODY"
put "$DISP_DROPIN" "$DISP_BODY"
put "$NM_DROPIN" "$NM_BODY"

if [[ $mode == dry ]]; then
  (( changed )) && echo "Dry run: nothing changed." || echo "Dry run: already in place."
  exit 0
fi

# Apply now, without restarting NetworkManager (that would drop the network): the new ordering
# counts from the daemon-reload on, and the dispatcher is (re)started here with --persist.
sysctl -q -w net.ipv4.ip_nonlocal_bind=1
systemctl daemon-reload
systemctl restart NetworkManager-dispatcher.service

echo
echo "check:"
printf '  ip_nonlocal_bind = %s\n' "$(sysctl -n net.ipv4.ip_nonlocal_bind)"
printf '  dispatcher       = %s (%s)\n' "$(systemctl is-active NetworkManager-dispatcher.service)" \
  "$(systemctl show -p ExecStart --value NetworkManager-dispatcher.service | grep -o 'argv\[\]=[^;]*' | head -1)"
printf '  NM after it      = %s\n' \
  "$(systemctl show -p After --value NetworkManager.service | tr ' ' '\n' | grep -c '^NetworkManager-dispatcher.service$')"
echo "Done. The boot and shutdown parts show at the next reboot."
