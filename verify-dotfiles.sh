#!/usr/bin/env bash
# Check that every stow package is present in the repo and correctly symlinked
# into $HOME. The list of links lives in install/links.sh.
#
#   ./verify-dotfiles.sh                 structure checks only
#   BACKUP=~/.dotfiles-backup/<date> ./verify-dotfiles.sh   also diff against a backup
#
# The backup diff is opt-in. It used to run automatically against the newest
# ~/.config.bak-*, which meant the script reported failure for every config
# that had legitimately changed since that backup was taken -- i.e. always,
# once the backup was more than a day or two old.

set -u

REPO="${REPO:-$HOME/dotfiles}"
BK="${BACKUP:-}"

if [[ -n $BK && ! -d $BK ]]; then
  echo "ERROR: BACKUP=$BK is not a directory."
  exit 2
fi

echo "Using REPO:   $REPO"
if [[ -n $BK ]]; then
  echo "Using BACKUP: $BK"
else
  echo "Using BACKUP: (none -- structure checks only; set BACKUP= to diff)"
fi
echo

# shellcheck source=install/links.sh
source "$REPO/install/links.sh"

fail=0
pad() { printf "%-42s" "$1"; }

for entry in "${LINKS[@]}"; do
  name="${entry%%|*}"
  pkg="${entry##*|}"
  repo_path="$REPO/$pkg/$name"
  live_path="$HOME/$name"

  echo "=== $(pad "$name") ==="

  # 1) repo copy exists
  if [[ ! -e $repo_path ]]; then
    echo "  ❌ Repo path missing: $repo_path"
    fail=1
  else
    echo "  ✅ Repo path exists:  $repo_path"
  fi

  # 2) live path is a symlink into the repo
  if [[ -L $live_path ]]; then
    target="$(readlink -f -- "$live_path" || true)"
    repo_real="$(readlink -f -- "$repo_path" || true)"
    if [[ -n $target && -n $repo_real && $target == "$repo_real" ]]; then
      echo "  ✅ Symlink OK: $live_path → $(readlink -- "$live_path")"
    else
      echo "  ❌ Symlink points elsewhere:"
      echo "     live: $live_path → $(readlink -- "$live_path" || echo '?')"
      echo "     repo: $repo_path"
      fail=1
    fi
  elif [[ -e $live_path ]]; then
    echo "  ❌ Live path is not a symlink: $live_path"
    fail=1
  else
    echo "  ❌ Live path missing: $live_path"
    fail=1
  fi

  # 3) optional diff against a backup -- informational, never fails the run
  if [[ -n $BK ]]; then
    backup_path="$BK/$name"
    if [[ -e $backup_path ]]; then
      if diff -qr --no-dereference -- "$backup_path" "$repo_path" >/dev/null 2>&1; then
        echo "  ✅ Backup matches repo."
      else
        echo "  ℹ️  Differs from backup (expected if the config changed since):"
        diff -qr --no-dereference -- "$backup_path" "$repo_path" 2>/dev/null | head -n 10 | sed 's/^/     /'
      fi
    else
      echo "  ⚠️  No backup for: $name"
    fi
  fi

  echo
done

# Every file of a package has to be under one of the links, or nothing above looks at it (2026-12-22: 20 files
# were not, and one package was never linked at all).
echo "=== $(pad "links.sh is complete") ==="
unlisted=0
while IFS= read -r -d '' f; do
  covered=0
  for entry in "${LINKS[@]}"; do
    p="${entry##*|}/${entry%%|*}"
    [[ $f == "$p" || $f == "$p"/* ]] && { covered=1; break; }
  done
  (( covered )) || { echo "  ❌ Not in install/links.sh: $f"; unlisted=1; fail=1; }
done < <(git -C "$REPO" ls-files -z -- '*/.*')
(( unlisted == 0 )) && echo "  ✅ Every package file is under a link."
echo

# Hyprland's Lua config: catch syntax errors before they gate a login.
if command -v luac >/dev/null 2>&1; then
  echo "=== $(pad "hypr lua") ==="
  lua_fail=0
  while IFS= read -r f; do
    luac -p "$f" 2>/dev/null || { echo "  ❌ Lua syntax error: $f"; lua_fail=1; fail=1; }
  done < <(find "$REPO/hypr/.config/hypr" -name '*.lua' -not -path '*/_backup*' 2>/dev/null)
  (( lua_fail == 0 )) && echo "  ✅ All Lua files parse."
  echo
fi

if [[ $fail -eq 0 ]]; then
  echo "✅ All checks passed."
else
  echo "❌ Some checks failed. See details above."
fi

exit $fail
