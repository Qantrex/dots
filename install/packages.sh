# shellcheck shell=bash disable=SC2034
# Package lists for install.sh / install-hyprland.sh. Sourced, not run.
# Everything goes through yay, so AUR and chaotic-aur packages can sit in the
# same list as official ones.

# Needed before anything else (git + stow for the repo, pciutils for GPU
# detection, jq for editing app JSON settings, acl for spicetify's write access,
# python for `theme`, which renders the configs the links point at, glib2-devel for
# its `gresource`, which the GTK theme is built from).
PKG_BOOTSTRAP=(git stow base-devel pciutils jq acl python glib2-devel)

# The compositor and the pieces its config starts or calls.
PKG_DESKTOP=(
  hyprland hyprlock hyprpaper hyprpolkitagent
  xdg-desktop-portal-hyprland xdg-desktop-portal-gtk
  qt5-wayland qt6-wayland xorg-xwayland bubblewrap
  quickshell swayidle                # the shell (bar, notifications, OSD, launcher)
  cliphist wl-clipboard grim slurp playerctl brightnessctl libnotify
  polkit udisks2 upower xdg-user-dirs
  pavucontrol                       # right-click on the bar's status icons
)

# Only on a bare system: an existing Hyprland setup already has a working
# audio stack / network manager / login, and swapping those under a running
# system (pulseaudio -> pipewire, iwd -> NetworkManager) is not something to do
# unasked.
PKG_AUDIO=(pipewire pipewire-pulse pipewire-alsa pipewire-jack wireplumber)
PKG_NETWORK=(networkmanager bluez bluez-utils)
PKG_LOGIN=(greetd greetd-tuigreet terminus-font)

# Shell and terminal tools (.zshrc / .zsh_aliases / tmux / micro use these).
PKG_SHELL=(zsh fish starship tmux micro fzf zoxide eza bat ripgrep fd btop)

PKG_FONTS=(ttf-iosevkaterm-nerd ttf-jetbrains-mono-nerd ttf-nerd-fonts-symbols noto-fonts noto-fonts-emoji noto-fonts-cjk)
# nekosec theme: Maple Mono (terminals) and Departure Mono (bar, lock screen).
PKG_FONTS+=(maplemono-nf otf-departure-mono-nerd)

# Themes referenced by name from gtk/qt/hypr configs.
PKG_THEME=(
  qt5ct qt6ct papirus-icon-theme breeze-icons
  adwaita-cursors
  catppuccin-cursors-mocha   # nekosec: catppuccin-mocha-pink-cursors
)

PKG_APPS=(python-pillow foot firefox nautilus yazi imv zathura zathura-pdf-mupdf ffmpegthumbnailer imagemagick poppler resvg mpv fastfetch vesktop spotify spotify-adblock spotifast-bin spicetify-cli)

# Larp mode (larp.sh); whatever is missing is left out of the showcase.
PKG_APPS+=(cava tty-clock cbonsai asciiquarium pipes.sh)

# The root setup scripts in scripts/.config/scripts need these.
PKG_SYSTEM=(nftables pacman-contrib)

# Hardware -- picked by detect_hardware().
PKG_GPU_AMD=(mesa vulkan-radeon)
PKG_GPU_INTEL=(mesa vulkan-intel intel-media-driver)
PKG_GPU_NVIDIA=(nvidia-utils nvidia-settings)   # + nvidia-open / -dkms, see lib.sh
PKG_GPU_HYBRID=(nvidia-prime envycontrol)       # iGPU + NVIDIA laptops (gpumode)
PKG_LAPTOP=(tlp acpi)
PKG_ASUS=(asusctl)                              # powerprofile.sh / the shell's Power tile

# Optional, needs the multilib repo -- see setup_gaming() in lib.sh.
PKG_GAMING=(steam prismlauncher gamemode lib32-gamemode mangohud lib32-mangohud goverlay protonplus protontricks
  steamtinkerlaunch heroic-games-launcher-bin lutris boilr sgdboop-bin millennium)
