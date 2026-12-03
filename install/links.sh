# shellcheck shell=bash disable=SC2034
# Every symlink this repo puts into $HOME, as "path relative to ~|stow package".
# Sourced by install/lib.sh and verify-dotfiles.sh -- add new configs here.
#
# Each path is the exact point where the symlink lives. Usually that is a whole
# directory under ~/.config, but for apps whose config dir also holds session
# data or caches (vesktop, spicetify) only the themed part is linked. The
# installer creates each path's parent directory first, so stow links at exactly
# this level instead of folding a whole ~/.config/vesktop or ~/.local into the
# repo.
#
# Many of these are, in the repo, symlinks into theme/current (the rendered theme,
# see the README, "Themes"), so install/lib.sh renders a theme before linking.

LINKS=(
  ".config/hypr|hypr"
  ".config/quickshell|quickshell"
  ".config/foot|foot"
  ".config/micro|micro"
  ".config/fish|fish"
  ".config/gtk-3.0|gtk"
  ".config/gtk-4.0|gtk"
  ".local/share/themes/Current|gtk"
  ".config/qt5ct|qt5ct"
  ".config/qt6ct|qt6ct"
  ".config/kdeglobals|kde"
  ".config/scripts|scripts"
  ".local/bin/decide|bin"
  ".local/bin/away|bin"
  ".local/bin/theme|bin"
  ".local/bin/neko|bin"
  ".local/bin/claude-usage|bin"
  ".local/bin/atlas|bin"
  ".local/bin/agentic|bin"
  ".local/bin/dock|bin"
  ".local/bin/thread|bin"
  ".local/bin/run-logged|bin"
  ".local/bin/ssh-unlock|bin"
  ".local/bin/rbw-pinentry|bin"
  ".local/bin/inbox|bin"
  ".local/bin/context|bin"
  ".local/bin/desk|bin"
  ".local/bin/journal|bin"
  ".local/bin/voice|bin"
  ".config/systemd/user/service.d/10-agentic-inbox.conf|agentic"
  ".config/systemd/user/agentic-inbox@.service|agentic"
  ".config/systemd/user/agentic-inbox@.service.d/10-no-onfailure.conf|agentic"
  ".config/systemd/user/agentic-watch.service|agentic"
  ".config/systemd/user/agentic-watch.timer|agentic"
  ".local/share/dbus-1/services/org.freedesktop.secrets.service|keyring"
  ".local/share/dbus-1/services/org.gnome.keyring.service|keyring"
  ".local/share/applications/homerow.desktop|homerow"
  ".local/share/icons/hicolor/scalable/apps/homerow.svg|homerow"
  ".config/zsh|zsh"
  ".zshenv|zsh"
  ".zshrc|zsh"
  ".zsh_aliases|zsh"
  ".config/starship.toml|starship"
  ".tmux.conf|tmux"
  ".config/tmux/theme.conf|tmux"
  ".config/vesktop/themes|vesktop"
  ".config/spicetify/Themes|spicetify"
  ".config/spotify-adblock|spotify-adblock"
  ".local/share/applications/spotify.desktop|spotify-adblock"
  ".config/yazi|yazi"
  ".config/btop/btop.conf|btop"
  ".config/btop/themes/theme.theme|btop"
  ".config/cava/config|cava"
  ".config/mpv|mpv"
  ".config/fastfetch|fastfetch"
  ".config/imv|imv"
  ".config/cmus/monochrome.theme|cmus"
  ".config/cmus/rc|cmus"
  ".config/fontconfig/fonts.conf|fontconfig"
  ".config/glow/glow.yml|glow"
  ".config/nvim|nvim"
  ".config/zathura|zathura"
  ".local/share/nautilus/scripts|nautilus"
  ".config/pacman/makepkg.conf|makepkg"
  ".local/share/applications/larp.desktop|desktop-entries"
  ".local/share/applications/aerc-foot.desktop|desktop-entries"
  ".local/share/applications/micro-foot.desktop|desktop-entries"
  ".local/share/applications/yazi.desktop|desktop-entries"
)
