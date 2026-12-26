# My Dotfiles

<p align="center">
  <img src="https://img.shields.io/badge/Arch_Linux-grey?logo=arch-linux&logoColor=1793D1&style=for-the-badge">
  <img src="https://img.shields.io/badge/Hyprland-grey?logo=wayland&logoColor=4A90E2&style=for-the-badge">
  <img src="https://img.shields.io/badge/Stow-grey?logo=gnu&logoColor=A42E2B&style=for-the-badge">
</p>

Welcome to my **dotfiles** 👾
Managed with [GNU Stow](https://www.gnu.org/software/stow/) for clean symlinks and portability.

**Machines:** `bauarch`, ASUS Vivobook Pro 14X OLED (M7400QC) · Ryzen 9 5900HX · 2880x1800 @ 90 Hz, and `bauarch-pc`, a desktop (Ryzen 5 3600, RTX 2060 Super, two AOC screens). Same repo on both; see [Per-machine differences](#per-machine-differences).

---

## What's inside

| Package | What it configures |
| --- | --- |
| `hypr` | Hyprland compositor, hyprlock, hyprpaper |
| `quickshell` | The desktop shell ([Quickshell](#shell-quickshell)): bar, popouts, notifications, OSD, launcher |
| `zsh` | `.zshenv` (puts `~/.local/bin` on the PATH for every zsh, scripts too), `.zshrc` (oh-my-zsh), `.zsh_aliases`, functions (`gpumode`, `fixnet`, `hyprr`, …) |
| `starship` | Prompt |
| `fish` | Fish config (zsh is the login shell) |
| `foot` | Terminal emulator |
| `micro` | Terminal editor |
| `gtk` | GTK 3/4 theming |
| `qt5ct` / `qt6ct` | Qt5 / Qt6 theming (`colors/theme.conf` links to the theme) |
| `kde` | `kdeglobals` colours for KDE apps (kid3, ghostwriter, …) |
| `tmux` | `~/.tmux.conf` |
| `vesktop` | Discord theme (`themes/` only) |
| `spicetify` | Spotify theme (Ziro with the `theme` scheme from the current theme) |
| `spotify-adblock` | Ad/tracking filter + `spotify.desktop` that loads it |
| `homerow` | Launcher entry and icon for the homerow typing test, a Rust TUI in its own foot window (`scripts/homerow.sh`). The binary is built from `~/Projects/homerow` with `npm run deploy` |
| `yazi` | yazi file manager: Enter steps into folders and opens files in their desktop app (Shift+Enter for every choice, e.g. edit in place), keys `gn` Nautilus here, `gT` terminal, `gv` vault, colours from the theme (`theme/templates/yazi.toml`) |
| `nautilus` | Nautilus right-click scripts: Open in yazi, Open terminal here |
| `desktop-entries` | `yazi.desktop` and `micro-foot.desktop`: open in a foot window, so folders / text files can default to them. `claude-office.desktop` and its icon: starts `~/Projects/claude-office` |
| `btop` / `cava` | btop settings and `theme.theme`, cava config, both from the theme |
| `mangohud` | In-game overlay (`theme/templates/MangoHud.conf`): one compact line, hidden until Right Shift + F12, greys with gold/love when FPS or load get bad |
| `gamemode` | `gamemode.ini`: priority, performance CPU governor, and `scripts/game-mode.sh`, which turns Hyprland's blur, glow and animations off while a game runs, moves terminal jobs to 6 of the 12 threads, and puts both back after |
| `wireplumber` | `50-no-wine-stream-state.conf`: WirePlumber keeps no saved volume or output for Windows programs (Wine, Proton), which would otherwise stay in `~/.local/state/wireplumber/` under their `.exe` name |
| `millennium` | Steam's Quick CSS for Millennium (`theme/templates/steam-quick.css`): recolours the Simply Dark theme to the palette. See [Gaming](#gaming) |
| `mpv` / `imv` / `zathura` | Video, image and PDF viewers, black with Iosevka text |
| `fastfetch` | White logo, grey keys |
| `scripts` | Helper scripts (`set-default-apps.sh` sets what opens folders, images, PDFs, audio, text; `setup-input-devices.sh` installs the udev rules for the Keychron Q1 and the ATK mouse) |
| `bin` | Commands on `$PATH` in `~/.local/bin`: `theme` switches the desktop theme (see [Themes](#themes)), `decide a b` throws a pixel-rendered 3D coin to pick one, `lsend <ip> <file>` sends files to a LocalSend device by IP when discovery finds nothing (iPhones on protocol 2.2), `peer send <host> <text>` and `peer status <host>` let the main chat on one machine reach the one on another over ssh (a message that can't get through is kept and collected by the other machine: `peer collect`, hosts in `~/.config/peer/collect`; a thread's question round goes to the machine the owner is at: `thread away`); `q1` sets up the Keychron Q1 (lighting, Fn-layer keys; `q1-light.service` darkens it while the screens are off, see [Hyprland config](#hyprland-config)); `atk` sets up the ATK F1 V3 Ultimate+ mouse (DPI, polling rate, lift-off distance; stored in the mouse); `tv-stream` puts a browser on the TV: its own virtual screen and sound output, sent by Sunshine to Moonlight on an Apple TV, with a window of buttons on workspace 10 (`tv-stream setup` once, then `start` and `stop`; the firewall lets the TV in through a rule file in `/etc/nftables.d/`) |
| `cmus` | `monochrome.theme` (terminal colour names, so it follows the theme) and an `rc` that loads it (cmus's autosave stays out of the repo) |
| `fontconfig` | `sans-serif` = Adwaita Sans, `monospace` = IosevkaTerm Nerd Font Mono |
| `glow` | Markdown viewer in the plain `notty` style |
| `nvim` | Minimal `init.lua`: the built-in `quiet` scheme on true black |

---

## Per-machine differences

One repo for both machines. Differences are picked by hostname (`/etc/hostname`), so nothing has to be switched by hand:

- **Hyprland:** `hypr/.config/hypr/lua/host.lua` gives `host.name`, `host.is_pc` and `host.file(dir, base, ext)`. Use `if host.is_pc then … else … end` for a setting that differs.
- **Other programs:** an optional `<base>-<hostname>.<ext>` next to the shared file. It includes the shared file and overrides only what differs. `host.file()` finds it.

| What | Laptop `bauarch` | Desktop `bauarch-pc` | Where |
| --- | --- | --- | --- |
| Monitors | internal panel, scale 2 | two AOC screens | `hypr/lua/monitors.lua` |
| Focus | keyboard decides: the mouse moves focus only with a click (`follow_mouse = 2`) | follows the mouse, so SUPER+N acts on the screen under the cursor | `hypr/lua/input.lua` |
| Workspaces | one screen: 1–10, mail/music/chat on 8/9/10 | per screen 1–10 (side screen = Hyprland 11–20), chat/music/mail on the side screen's 1/2/3 | `hypr/lua/workspaces.lua` |
| Shell: Local AI tile/icon (`ai-webui.sh`) | yes | no (2026-11-04: the desktop is a headless AI node instead) | `quickshell/.../services/Scripts.qml` (`Host.isLaptop`) |
| Shell: battery, touchpad, power profile, brightness | yes | no (no battery, touchpad, asusctl or backlight) | `quickshell/.../services/` |
| Shell: GPU in the System popout (`nvidia-smi`) | no (it would wake the dGPU) | yes | `quickshell/.../services/Sys.qml` |
| Idle | dim, lock, screens off, suspend on battery | lock + quiet mode (`away --idle`), screens off, **never suspends** (AI node; only pc-guard or an armed `night` may sleep it) | `scripts/idle.sh` |
| Power | asusctl profiles, SUPER+F1/F2/F3, low-battery warnings from the shell | none of those; SUPER+F1 or `away`: lock, screens off, `pc-quiet on` (CPU boost off, EPP power, GPU at 125 W) until unlock. One-time: `sudo ~/.config/scripts/setup-pc-quiet.sh` (the installer offers it). Fans are the BIOS's job: Q-Fan custom curve, flat ~20–30 % up to ~60 °C, then up to 100 % at ~80 °C, a few seconds of fan step up/down | `bin/away`, `scripts/pc-quiet`, `hypr/lua/keybinds.lua` |

---

## Install

Two installers, both safe to re-run. Pass `--dry-run` to see every command
first, or `--yes` to take the default answer to every question.

### From a bare Arch install

For the state `archinstall` leaves with the **Minimal** profile: base
system, kernel, bootloader, and a user with sudo. Log in on the TTY, get
online (`nmtui` or `iwctl`), then:

```bash
curl -fsSL https://raw.githubusercontent.com/Qantrex/dots/main/install.sh | bash
```

or, with the repo already cloned, `~/dotfiles/install.sh`. It:

1. updates the system and installs git, stow and yay (optionally adds the
   [chaotic-aur](https://aur.chaotic.cx) repo so AUR apps come prebuilt)
2. detects the GPU (AMD / Intel / NVIDIA, hybrid → `envycontrol`), laptop and
   ASUS hardware and installs drivers and tools for it
3. installs PipeWire, NetworkManager, bluetooth, Hyprland and everything the
   config starts, the shell tools, fonts, themes and apps
4. links the dotfiles (anything in the way goes to `~/.dotfiles-backup/<date>/`)
5. sets up oh-my-zsh and its plugins and makes zsh the login shell
6. enables the services and the greetd + tuigreet login screen
7. applies the Discord, Spotify and (optionally) Firefox themes, and offers
   Steam, Prism Launcher and the gaming tools (`setup_gaming`, turns on multilib; see [Gaming](#gaming))
8. offers the one-time root scripts: firewall, ASUS power profiles,
   maintenance, boot tuning (off by default -- written for this laptop)

Then reboot.

### Onto an existing Hyprland setup

```bash
git clone https://github.com/Qantrex/dots.git ~/dotfiles
~/dotfiles/install-hyprland.sh
```

Same as above, except it leaves graphics drivers, the audio stack, the
network manager and your display manager alone (greetd only if there is
none). Your old `hypr`, `quickshell`, `foot`, ... configs are moved to
`~/.dotfiles-backup/<date>/`, and it warns about things that clash with
this setup (dunst/swaync/mako vs the shell's notifications, hypridle vs swayidle, swww vs hyprpaper).

### After the first login

Spotify has to run once before spicetify can theme it: start it, log in,
quit, and run the installer again. It only does what's still missing.

### Layout

```
install.sh            bare Arch → full desktop
install-hyprland.sh   existing Hyprland → these dotfiles
install/lib.sh        the steps both share
install/packages.sh   package lists
install/links.sh      every symlink into $HOME (also read by verify-dotfiles.sh)
theme/                the themes, their templates and the rendered one (see Themes)
```

To add a config: put it in a stow package, add its path to
`install/links.sh`, and if it needs packages, add them to
`install/packages.sh`. `tests/run` runs all tests, several at a time.

Check the links at any time with `~/dotfiles/verify-dotfiles.sh`. After a
`git pull` that added, moved or removed configs, `~/dotfiles/install-hyprland.sh --links`
renders the theme and redoes the links, without packages or sudo.

---

## Hyprland config

Hyprland uses the **Lua** config format, which replaced hyprlang as the
supported format in Hyprland 0.55.

```
hypr/.config/hypr/
├── hyprland.lua          entry point, requires the modules below
├── lua/
│   ├── apps.lua          programs used elsewhere in the config
│   ├── monitors.lua
│   ├── env.lua
│   ├── look.lua          gaps, borders, blur, glow, shadows, animations
│   ├── input.lua         keyboard, touchpad, gestures
│   ├── keybinds.lua
│   ├── rules.lua         window + layer rules
│   ├── permissions.lua
│   └── autostart.lua     runs on the `hyprland.start` event
└── hyprlock.conf         separate program, still hyprlang
```

Each `require` runs in its own scope, so an error in one module does not stop
the others from loading.

The previous hyprlang config lives in git history, at the commit before it
was removed:

```bash
git show 8122bbf:hypr/.config/hypr/_backup-hyprlang-2026-09-23/hyprland.conf
```

### Keybindings

`SUPER` is the modifier. `hyprctl binds` lists everything with descriptions.

| Key | Action |
| --- | --- |
| `T` / `A`,`R` | Terminal / launcher |
| `E` / `CTRL+E` | Files: yazi / Nautilus |
| `C` / `L` | Clipboard history / lock |
| `N` / `Escape` | Notifications / session menu (lock, suspend, log out, restart, shut down) |
| `SHIFT+E` / `SHIFT+W` | Emoji / wallpaper picker |
| `SHIFT+T` | Typing test (homerow) |
| `SHIFT+L` | [Larp mode](#larp-mode) on and off |
| `Q` / `V` / `F` | Close / float / fullscreen |
| `arrows` | Move focus (`+SHIFT` moves the window, `+ALT` throws it to the screen on that side) |
| `1`–`0` | Workspace on the screen you're on: each screen has its own 1–10 (`+SHIFT` moves the window there; `hypr/lua/workspaces.lua`) |
| `S` | Scratchpad |
| `ALT+F` | Maximize |
| `D` / `SHIFT+D` | Quick ask (Claude, Sonnet) / a fresh quick ask about the clipboard, text or image (`claude-ask.sh`) |
| `CTRL+S` | Screenshot region → file + clipboard |
| `SHIFT+F` | Screenshot region (flameshot) → Claude Code → answer as a faint bottom-right overlay (`~/.config/scripts/claude-screen/`) |
| `F1` / `F2` / `F3` | Power profile: Quiet / Performance / Balanced |
| `SHIFT+S` | Screenshot menu: region, window, monitor, all screens |
| `SHIFT+R` | Reload config and restart the shell |
| `SHIFT+V` | Unlock `~/Vault` and open it ([Vault](#vault)) |

`Fn+F6` (no `SUPER`) turns the touchpad on and off, as does the Touchpad tile in
the control centre (a crossed-out mouse in the bar means it is off). The state survives reloads and reboots
(`~/.config/scripts/touchpad.sh`).

The Keychron Q1's Fn layer sends F13-F16, which Hyprland binds (no `SUPER`):

| Keys | Action |
|---|---|
| `Fn+Esc` | Lighting: solid white or a mint splash |
| `Fn+Ins` | Talk to the main Claude chat: hold while speaking, like `SUPER+CTRL+D` |
| `Fn+PgUp` | Screenshot region to file and clipboard |
| `Fn+PgDn` | Ask Claude about a region |
| `Fn+Home` | End (the Q1 ISO has no End key) |

The keymap is stored in the keyboard. `q1 keys` compares it with the list in `bin/.local/bin/q1` and
`q1 keys apply` writes it back, for example after a factory reset; `q1 keys stock` returns to the map as it came
(`bin/.local/share/q1/keymap-stock.json`). The lighting goes dark while every
screen is off and comes back with them (`q1 light follow`, `q1-light.service`). `q1` talks to the keyboard
over VIA raw HID, which needs the udev rule from `sudo ~/.config/scripts/setup-input-devices.sh` (the
installer offers it; it also allows ATK Hub in Chrome for the ATK mouse).

`atk` does the same for the ATK mouse: it compares the settings stored in the mouse with the list in
`bin/.local/bin/atk`, and `atk apply` writes them back. The mouse has to be awake, so move it first.

---

## Shell (Quickshell)

One Quickshell process (`quickshell/.config/quickshell`, QML) is the whole
desktop shell. It replaced waybar, mako, swayosd, batsignal and the wofi menus
on 2026-11-12. The idea: **quiet by default, visible when something needs you**,
and every click opens something you can act in instead of another program.

**Bar** (32 px, three floating islands, blurred by Hyprland):

- **Left:** occupied workspaces as their apps' icons (greyed); the active one is
  a white pill, urgent ones pulse. A pin shows while the scratchpad has windows.
- **Centre:** the time, plus the next deadline when one is due within 2 days
  (`· ITP tomorrow`, gold on the day). The player shows while music plays (and
  5 minutes after a pause): click = media popout, middle = play/pause, scroll =
  previous/next.
- **Right, exceptions** (each only while it applies): mic / camera / screen share
  in use (love), homelab problems (love) or approvals waiting (gold), vault open,
  touchpad off, power profile above Quiet, local AI on, Claude sessions waiting for
  you (click: switch your terminal to it, `dock show --focus`; middle-click: go to its terminal; right-click:
  dismiss; `claude-jump.sh`, fed by the session hook in claude-config), Claude usage over 70 %, RAM over 85 % (gold),
  In theme `root-agentic` these three Claude items become one agent item (`bar/AgentItem.qml`): a gold
  count of what needs you (sessions waiting, threads that need you), else how many threads are at work,
  plus the usage from 70 %. Click: your terminal on tmux `main` shows the one that needs you first, else
  the main chat (`dock show --focus`); middle: the one that waited longest, in its own terminal; right:
  dismiss the waiting marks.
  caffeine, Do Not Disturb, unread notifications, no or limited network.
- **Right, status:** network, Bluetooth (only with a device connected), volume,
  battery (percentage only on battery; gold under 30 %, love under 15 %). One
  click target: the control centre. Scroll = volume, middle = mute, right =
  pavucontrol. The tray hides behind the chevron.

**Popouts:** *control centre* (volume, mic and per-app sliders, output/input
device, brightness, Wi-Fi list with password entry, Bluetooth devices with
battery and pairing, power profile, touchpad, vault, Do Not Disturb, caffeine,
local AI, battery time, lock/suspend/restart/shut down); *day* (click the clock:
date, weather, month calendar with deadline dots, today's lessons, deadlines,
to-dos you can tick off); *media*; *system* (CPU, RAM, temperature, fan, GPU on
the PC); *notifications*; *homelab*; *tray*.

**The day popout's data** comes from the homelab agent's Companion API
(`GET /api/v1/state`, the same as the iOS app: WebUntis, Moodle, the notes'
`due:` dates, Home Assistant to-dos), reached over the tailnet. Its URL is not
in this repo: put it in `~/.config/homelab/api-url` (one line). Without it the
popout shows the calendar only.

**Launcher** (`SUPER+A`/`R`): apps (ranked by use), clipboard (`SUPER+C`), emoji
(`SUPER+SHIFT+E`), screenshot (`SUPER+SHIFT+S`), wallpaper (`SUPER+SHIFT+W`) and
session (`SUPER+Escape`). Tab switches mode, Enter runs, Shift+Del removes a
clipboard entry. The emoji list is generated: `python3 -I tools/gen-emoji.py`.
In theme `root-agentic` a Claude mode sits right after Apps (one Tab, or `qs ipc
call launcher open agent`). A typed line goes to the main chat through its inbox
(typed in when it is idle, queued while it is busy), to the main chat as a thread
to start, or straight into a running thread (`thread send`, which refuses while
that thread has a question open or text typed, and then says so in a
notification). Below that, and alone with nothing typed, the main chat and the
threads: Enter shows one in your terminal on tmux `main` (`dock show --focus`). Only Enter in this mode reaches Claude; searching never does.
`AGENTIC_BIN` points the mode at stand-ins for `inbox` and `thread` in tests.

Workspaces know their thread in `root-agentic`. A workspace belongs to the
thread whose folder its windows work in: the folders of every process under
each window, and for a tmux client the folder of its pane
(`agentic-shell workspaces`, which reads `/proc` and tmux every 5 seconds and
uses no Claude). When threads share a folder, a subfolder named like a thread
decides (`~/Notes/Trip` for a thread `trip`). Typing `pin` in the Claude mode
pins the workspace to a thread instead, or unpins it (`agentic-shell pin`,
kept in `~/.local/state/agentic/workspace-pins.json`). Such a workspace gets a
small dot in the bar (gold: the thread needs you, white: it works, grey: it
waits). The Claude mode lists it first.

**Notifications:** popups top right, 5 s (critical ones stay, with a love
border); hover pauses them. Everything stays in the history (`SUPER+N`) until
dismissed. Do Not Disturb keeps critical ones only.

**OSD:** volume (from anywhere), mic mute and brightness, bottom centre.

**Claude threads in the bar** (`bar/AgentItem.qml`, every theme): a grey robot
with the number of working threads while all is well; a gold name waits for me, a
rose name with a triangle is stuck. Click a name to go to that thread.

**Agentic parts** (theme `root-agentic` only, `services/Agentic.qml`): the
thread dots on the workspaces and the Claude mode of the launcher above. They exist only while the theme renders `agentic.json`; in
every other theme `Agentic.enabled` is false. The agent panel this theme had
(the main chat and its threads as tabs on the right edge, with cards to answer
permission requests) was removed on 2026-11-29: the main chat is always open in
a terminal, and everything is answered there. Notifications from the session
hook are the same as in `root` (click: `dock show --focus`).

The theme has its own lock screen, `agentic-lock`: a Quickshell config of its
own (`quickshell/lock/`), run as a separate process like hyprlock, so that a
reload of the desktop's shell never touches a locked session; it doesn't watch
its files either, so editing the shared `services/` doesn't reload it. It shows the
clock, the date, the password field (checked through PAM with hyprlock's
service) and a short brief: by default only the lines of `agentic brief` that
say how many (late tasks, waiting threads, new inbox events, the week's usage),
never task names or subjects. `lock_brief` in the theme's `agentic.json` can be
`full`, `counts` or `off`. When it can't lock (another lock runs, the
compositor doesn't confirm within 3 s) or ends in any other way than an
unlock, `agentic-lock` starts hyprlock, and `misc.allow_session_lock_restore`
lets hyprlock take over a session whose lock died. `agentic-lock --trial [N]`
unlocks by itself after N seconds (default 90) for the first try. On the laptop
idle.sh locks with `agentic-lock`, which uses hyprlock in every other theme; the
PC keeps hyprlock for now.

`SUPER+CTRL+D` talks to the main chat (`voice`): during a take `voice` runs a
`whisper-server` on 127.0.0.1 with the model loaded and a 15 s audio window
(about 0.5 to 1.2 s per pass on this laptop, several cores busy while you speak),
and the words so far show in one notification that updates in place. What is
sent is a fresh `whisper-cli` pass over the whole take (1 to 4 s after release).

**IPC** (`qs ipc show` lists all): the scripts call `qs ipc call bar refresh
<vault|touchpad|powerprofile|ai>` after a change; keybinds use `launcher toggle
<mode>`, `bar popout <name>`, `osd brightness`; also `notifs dnd`, `caffeine
toggle`, `homelab refresh` and `agentic refresh` (the theme's enter hook) and
`agentic status` (`on` or `off`).

Every bar icon has a tooltip (what it is, what the clicks do).

`scripts/shell.sh` starts it (autostart) and restarts it if it crashes, so a
crash never leaves the session without a bar and notifications; `shell.sh
restart` (SUPER+SHIFT+R, `hyprr`) restarts it on purpose. Quickshell also
reloads itself when a file changes. The config is `~/.config/quickshell`, the
log `qs log`, the look and colours `services/Theme.qml`.

The Hyprland config is Lua, so dispatches from the shell and scripts are Lua as
well: `hyprctl dispatch 'hl.dsp.focus({ workspace = "e+1" })'`, not
`hyprctl dispatch workspace e+1` (that fails).

---

## Larp mode

`SUPER+SHIFT+L` (or "Larp mode" in the launcher) opens the r/unixporn showcase on its own workspace: fetch,
clock, bonsai, btop, aquarium and cava on another wallpaper. Press it again and it is gone. Your windows are
not touched, and programs that aren't installed are left out.

- `scripts/larp.sh` opens and closes it, `hypr/lua/larp.lua` has the layout, gaps and transparency,
  `scripts/larp/` the fetch and btop configs.
- It is made for screenshots, so there is no user@host, process list, disk or address. While it shows, the bar
  leaves out deadlines, Claude items and everything but music in the player, and notifications only go to the
  history (critical ones still pop up).
- The wallpaper is `arch-hoodie-girl-mono.png` in `~/Pictures/Wallpapers` (`LARP_WALLPAPER` for another one);
  without the file yours stays.
- `python3 tests/test_larp.py` tests it without touching the desktop.

---

## Power profiles

The laptop exposes an ACPI platform profile (`quiet` / `balanced` /
`performance`) that drives both the EC fan curve and, through `amd-pstate`, the
CPU energy-performance preference. This Vivobook does **not** support custom fan
curves or PPT tuning (`asusctl fan-curve` reports no `FanCurves` interface and
`asusctl armoury list` is empty), so the platform profile is the only fan lever.

Switch with `SUPER+F1`/`F2`, the Power tile in the control centre, or:

```bash
~/.config/scripts/powerprofile.sh quiet|balanced|performance|toggle|cycle
```

No root needed — `asusctl` is authorised through polkit.

### One-time setup

```bash
sudo ~/.config/scripts/setup-power-profiles.sh
```

TLP's defaults otherwise fight the platform profile (it re-applies
`PLATFORM_PROFILE_ON_AC` on every AC/battery transition) and can pin the CPU to
its base clock. The script disables just those TLP parameters, keeps boost
enabled, and leaves TLP's USB/PCIe/disk/Wi-Fi power saving alone. It backs up
everything it edits; `--undo` reverts it and `--show` prints the current state
plus which config file wins for each setting.

Measured on this machine:

| Profile | peak 1-core | CPU fan under load |
| --- | --- | --- |
| Quiet | 4042 MHz | 3500 RPM |
| Performance | 4464 MHz | 7300 RPM |

Sustained all-core is thermally limited to ~3.3 GHz in both; the difference is
burst clock and cooling aggressiveness.

---

## GPU mode

The dedicated RTX 3050 is switched with [envycontrol](https://github.com/bayasdev/envycontrol)
via the `gpumode` zsh function:

```bash
gpumode off     # integrated AMD only (battery)
gpumode on      # dedicated NVIDIA
gpumode status  # mode, initramfs size, MODULES line
```

`gpumode` also rewrites `MODULES=` in `/etc/mkinitcpio.conf` to match the mode,
*before* handing over to envycontrol (which rebuilds the initramfs itself).
In nvidia mode the modules are needed for early KMS; in integrated mode they
are blacklisted and never load, but mkinitcpio would still pack them plus
~109 MB of GSP firmware — a 142 MB versus 48 MB initramfs.

---

## Gaming

Steam with GE-Proton as the default for every Windows game, MangoHud and gamemode
on through launch options, and the other launchers set to the same defaults.

- **Sharp X11 apps.** `xwayland.force_zero_scaling` (look.lua) lets Steam and Proton
  games render at the screen's real resolution instead of being upscaled from 1/1.25.
  They scale themselves from `Xft.dpi`, which `scripts/xwayland-dpi.sh` sets at
  login (96 x the largest monitor scale). Steam ignores `STEAM_FORCE_DESKTOPUI_SCALING`
  and `-forcedesktopscaling`; it only follows `Xft.dpi`.
- **GE-Proton.** Downloaded with ProtonPlus into
  `~/.local/share/Steam/compatibilitytools.d`, chosen in Steam under Settings >
  Compatibility. After a new GE release: download it in ProtonPlus, pick it there,
  and change Heroic's default (Settings > Wine) too.
- **Launch options.** Per game, in Properties: `mangohud gamemoderun %command%`, with
  `PROTON_ENABLE_NVAPI=1` in front for DLSS games.
- **gamemode and MangoHud.** See the `gamemode` and `mangohud` rows above. Check
  with `gamemoded -t`; while a game runs, `gamemoded -s` says "active".
- **Steam's look.** Millennium (AUR `millennium`, hooks in through a `libXtst.so.6`
  link in Steam's folder) with the Simply Dark theme cloned into
  `~/.local/share/Steam/millennium/themes/simply-dark` and set as `activeTheme` in
  `~/.config/millennium/config.json`. The `millennium` package here links
  `quick.css`, which swaps Simply Dark's colour variables for the palette. The
  store pages are Valve's website and keep their own colours.
- **Other launchers.** Heroic (`~/.config/heroic/config.json`) uses Steam's GE-Proton,
  MangoHud, gamemode and DLSS, and installs into `~/Games/Heroic`. Lutris
  (`~/.local/share/lutris/system.yml`) installs into `~/Games` with gamemode and
  MangoHud. BoilR adds both libraries to Steam as shortcuts, and SGDBoop sets their
  artwork from SteamGridDB. SteamTinkerLaunch is registered as a compatibility tool
  for per-game tweaks. These settings live outside the repo because the apps
  rewrite their files.

---

## Boot time

```bash
sudo ~/.config/scripts/optimize-boot.sh   # --dry-run / --show also available
```

One-time pass that fixes a `quit` → `quiet` typo in the kernel cmdline, wires
up `amd-ucode`, adds a fallback boot entry (there was none, and
`loader.conf` has `timeout 0` — hold Space at boot for the menu), trims the
initramfs for the current GPU mode, and socket-activates docker and libvirtd.
It used to drop the plymouth splash (~500 ms); there is no splash any more
(see below).

> Containers with `restart: always` and VMs marked autostart will no longer
> come up by themselves at boot — they start when something first touches
> docker/libvirt.

### Boot and login style

```bash
sudo ~/.config/scripts/setup-boot-style.sh   # --dry-run / --boot / --greeter / --palette / --undo
```

- **Boot:** no splash. With the quiet flags the plain console stays black for a
  second or two, then the login. (A plymouth theme that animated a fake boot log
  was removed on 2026-11-15; `--boot` takes out its hook, `splash` and the theme.)
- **Console:** the same grey 16-colour palette as foot on the kernel command line
  (`vt.default_red/grn/blu`, slot 0 stays black as the background) and Terminus
  32 px (`ter-v32b`), so TTYs match the desktop and are readable on the
  2880x1800 panel. `--palette` updates only the colours, without rebuilding the
  initramfs.
- **Login:** greetd runs `/etc/greetd/tuigreet.sh` (`install/greeter/tuigreet.sh`,
  shared by both machines): plain tuigreet on black, grey theme, remembered user,
  date and time. No animated background.

Needs `terminus-font greetd-tuigreet`.

### Login keyring

The login password is the only one at login. greetd hands it to `pam_gnome_keyring`, which unlocks the
keyring called `login` in the systemd `gnome-keyring-daemon` (the D-Bus files in `keyring/` make apps use that
daemon instead of starting a second one). Everything that used to ask after the login reads from there:
`ssh-unlock --login` takes the ssh passphrases, and rbw (`rbw config set pinentry ~/.local/bin/rbw-pinentry`)
the Bitwarden master password, which aerc needs at start for its mail passwords. So the login password now
opens the ssh keys and the Bitwarden vault too. The Vault's master password re-prompt still asks.

```bash
ssh-unlock --save; rbw-pinentry --save          # once: put the secrets in the keyring
~/.config/scripts/setup-login-keyring.sh        # /etc/pam.d/greetd (sudo) and keyring "login"; --dry-run
```

Then log out and in. The keyring password has to be the login password; after changing the login password
with `passwd`, change the keyring's too (Seahorse), or the next login asks for the keyring once.

---

## Maintenance

```bash
sudo ~/.config/scripts/maintain.sh   # --dry-run / --show also available
```

Re-runnable; every step checks before acting. It prunes the pacman cache
(which pacman never trims on its own — this machine reached **108 GB** across
21,420 files, including 50 versions each of `ollama-cuda`, `ollama` and
`linux`) and enables `paccache.timer` so it stays pruned. It also enables
`fstrim.timer`, masks the `systemd-sslh-generator` that SIGABRTs on every
boot, silences the `nvidia-utils` modules-load entry that logs
`could not find module by name='off'` in integrated GPU mode, and tightens
`/boot` permissions.

> `/boot` is vfat, so `chmod` is a no-op there — permissions come from the
> `fmask`/`dmask` mount options. The script edits fstab, backs it up, and
> restores it if the remount fails.

Orphaned packages are **reported, never removed**: "orphan" only means nothing
depends on it, and toolchains you invoke directly (`dotnet-sdk`, `clang`,
`doxygen`, `ant`) all qualify.

---

## Themes

The whole desktop switches between themes with one command:

```bash
theme                 # the current theme and the ones there are
theme set root        # render a theme and switch everything to it
theme apply           # render the current theme again (after editing a palette or template)
theme render NAME DIR # only render into DIR, change nothing (to diff or check a theme)
theme preview NAME OUT.png # draw a mock desktop of a theme into a PNG
```

There are three themes:

- **root**: true-black monochrome (`#000000`, white and greys) for the OLED
  panel. Selections, buttons and active states are greys or white. Rosé Pine Moon
  colour appears only where it helps reading: love / gold for errors and
  warnings, and rose / iris for Discord mentions and links and for syntax
  highlighting. It is never used as a full-app theme.
- **root-agentic**: root with the agent as part of the desktop. It has no
  palette of its own (`base = "root"`), so it looks exactly like root. It adds
  one rendered file, `agentic.json`, which switches on the shell's agentic parts
  (see [Shell](#shell-quickshell)), and an `enter` hook that tells the shell to
  look. It starts
  no units and adds no keybinds. `theme set root` is the way back at any time,
  and `agentic-shell leave-check` (run from root) switches there and back and
  compares what is running before and after: units, layers, keybinds, windows,
  the shell's processes. The tag `pre-agentic-os` marks the repo before any
  of this.
- **nekosec**: neon catgirl opsec. Purple-black (`#0b0710`), hot pink for
  everything that marks "this one", mint and lavender for the rest, and no blue
  (lavender takes the terminal's blue slot). Maple Mono NF in the terminals,
  the Departure Mono pixel font in the bar and on the lock screen, pink Papirus
  folders (`Papirus-Neko`) and the Catppuccin Mocha pink cursor. The wallpaper
  (`themes/nekosec/wallpaper.svg`) is a seeing stone with cat ears; the lock
  screen takes the passphrase in its eye. Its own templates are the window
  border gradient (`hypr.lua`), `hyprlock.conf`, the cava and btop gradients,
  `tmux.conf`, `zsh-colors.zsh`, `starship.toml` and `neko.json`. Its wallpaper is rendered once into `~/Pictures/Wallpapers`:

  ```bash
  resvg --monospace-family "DepartureMono Nerd Font" -w 2880 -h 1800 \
    ~/dotfiles/theme/themes/nekosec/wallpaper.svg ~/Pictures/Wallpapers/nekosec-seeing-stone.png
  ```

  (`resvg`, not `rsvg-convert`: librsvg leaves out the text set on the arcs.)

  nekosec goes much further than colours:

  - **Pictures.** `neko` (`bin/.local/bin/neko`), a daemon its `enter` hook starts as
    the user unit `nekosec` and its `leave` hook stops, fetches catgirls and
    catboys from the sources of the `catgirl` command. Every 10 minutes one becomes a
    "surveillance feed" wallpaper (a neon backdrop, target brackets, an agent panel
    with class, threat level, clearance and the artist) and arrives with a short
    glitch; now and then the wallpaper glitches on its own. The glitch is drawn by
    the shell (`neko/Glitch.qml`, a layer just above the wallpaper: shifted bands and
    pink/mint colour splits, hyprpaper switched underneath at the peak), so it also
    plays for `neko next` and for a wallpaper picked in the launcher. Picking a
    wallpaper with SUPER+SHIFT+W pauses the changing. `neko` shows the state; `neko next`, `pause`, `resume`,
    `save`, `open`, `interval MIN`, `glitch on|off` and `sound NAME|off` do what they
    say. `neko mode sfw|mixed|nsfw` switches the pictures; sfw is the default and
    follows Danbooru's "general" rating on every source. Child characters are
    skipped in every mode, school tags outside sfw. The lock screen portrait and
    the terminal greeting only ever use pictures rated safe.
  - **Shell.** Cat ears on every bar island, on every pill (workspaces, hovered bar
    items, launcher tabs, active tiles), on the launcher, on notification popups and on every window (a
    click-through layer, `quickshell/.../neko/WindowEars.qml`, fed by `hyprctl`);
    they twitch now and then, and a window's ears twitch when it gets focus.
    Pink, lavender and mint gradient frames on islands, popouts, tooltips,
    notifications, the OSD and the launcher. A bar island with the current
    catgirl (left click next, middle save, right open the page, scroll pause), her
    mood and an opsec line: firewall, VPN or Tor, and how many cameras and
    microphones are in use. Notifications get a kaomoji by urgency, the catgirl
    when an app sends no icon, and a sound; the volume and brightness OSD shows a
    face that follows the level. All of it hangs on `services/Neko.qml`, which only
    turns on when the current theme renders `neko.json`, so other themes look
    exactly as before.
  - **Terminal.** A kaomoji instead of your name in the greeting, the prompt
    (starship with the theme's own `starship.toml`; the face reacts to the last
    command) and tmux, and the catgirl in the greeting (sixel, also through tmux).
  - **Lock screen.** The last safe catgirl as a framed portrait with her artist,
    next to the stone's eye.
  - **Apps.** Discord: pink brand colour, a gradient window frame, cat ears on
    avatars. Spotify: gradient progress bars, a glowing cover with cat ears, pink
    rows. Firefox: the selected tab in pink with cat ears, a gradient line under the
    toolbar. aerc: a pink, lavender and mint styleset. GTK selections and suggested
    buttons in pink (`gtk_accent`), Qt highlights in pink. Discord changes at
    once, Spotify and Firefox on their next start.
  - **Sounds.** Three sets, `chirp`, `robo` and `blip` (`sounds/make.sh` builds
    them): on notifications, on unlock and when the daemon starts.

The launcher has a Theme mode (Tab to it, or `qs ipc call launcher open theme`).
It lists every theme with its description and a preview of the desktop in that
theme, marks the current one, and Enter runs `theme set` for the highlighted one.
`theme preview` draws these previews: a mock desktop built as SVG from the theme's
own rendered values (its wallpaper, the three bar islands with the theme's colours,
font and radius, two tiled terminal windows with its border colours, gaps, rounding
and terminal palette) and turned into a PNG by `resvg`. Nothing is ever captured
from the real screen. The launcher asks `theme previews` for the missing ones and
keeps them in `~/.cache/theme-previews/`; the file name carries a hash of the theme,
its templates and its wallpaper, so a changed theme draws a fresh preview.

### How it works

```
theme/
├── themes/<name>/theme.toml    one file per theme: palette, terminal colours, fonts, look, assets
├── themes/<name>/templates/    optional: a theme's own version of a template (e.g. hyprlock)
├── templates/                  one template per app, with {{ ... }} where values go
├── generators/gtk.py           builds the GTK 3/4 theme from the installed Adwaita
├── generators/yazi_template.py writes templates/yazi.toml from yazi's preset (after a yazi update)
├── build/<name>-<time>/        the rendered theme (git-ignored)
└── current -> build/…          what the apps read (git-ignored)
```

`theme set` (`bin/.local/bin/theme`) renders every template into a fresh
`build/` folder, then swaps the `current` link in one step, so apps never see a
half-written theme. Tracked files never change when you switch, and nothing runs
between switches (except what a theme's own hooks start). The configs in the repo reach `theme/current` in one of two
ways:

- **An include line** where the app can include a file: foot, tmux, zathura,
  mpv, nvim, Hyprland (`lua/theme.lua`) and the shell (`Theme.qml` reads
  `theme.json`). The link sits next to the config, named `theme.*`.
- **The config file itself is a symlink** into `theme/current` where the file is
  mostly colours or the app has no include: btop, cava, imv, micro, yazi, Vesktop,
  spicetify, zsh colours, Qt (qt5ct/qt6ct and their colour scheme), kdeglobals,
  GTK settings and `gtk.css`, fontconfig, hyprlock, and the GTK theme
  (`~/.local/share/themes/Current`). To change such a config, edit its template
  in `theme/templates/` and run `theme apply`; an edit to the live file is lost
  on the next switch.

The links are relative, so the repo has to live at `~/dotfiles` (as the install
assumes anyway). The installer renders the theme before it links anything.

After a switch, Hyprland, the shell, GTK (gsettings), the cursor, tmux, Discord
and the wallpaper change at once (Vencord watches its themes folder, so `theme`
touches the link there). Spotify (spicetify is refreshed), open terminals, btop, yazi, nvim and zathura show the new theme the next time they
start. Firefox keeps its own theme (`assets.firefox` names the right one); a theme can add to its chrome through `firefox-userChrome.css`, linked by the installer (`setup_firefox_chrome`), which Firefox reads at its next start.

### Templates

A template is the app's config with `{{ expression }}` where a value goes.
Everything in the theme's `[colors]` is a name (`bg`, `fg`, `text`, `accent`,
`on_accent`, `love`, `gold`, `iris`, …), plus `term.red` and the other terminal
colours, `font.mono`, `look.radius`, `asset.wallpaper` and the theme's `theme`
name and `dark` flag. Colours print as `#rrggbb` and have formats for other
syntaxes: `.hex` (`rrggbb`), `.hexa`, `.argb` (Qt), `.dec` (`r, g, b`), `.csv`,
plus `.a(0x2e)` / `.alpha(0.18)` for transparency.

Greys are written as `tone(0x55)`: that many 255ths of the way from `bg` to
`fg`. In root that is exactly `#555555`, so root renders byte for byte like the
old hand-written configs; in a theme with another `bg` and `fg` the same step
lands between its own two ends. Places that mark "this one" (selection, the
active tab or tile, today in the calendar, slider levels) use `accent` and
`on_accent` instead, which in root are white and black.

### A new theme

1. Copy `theme/themes/root/theme.toml` to `theme/themes/<name>/theme.toml` and
   change the palette, fonts, look and assets.
2. `theme render <name> /tmp/x` and look through the files, then `theme set <name>`.
3. Where the tone steps don't suit the new palette, copy that template to
   `theme/themes/<name>/templates/` and change it there. To only add to a long
   template (Discord's or Spotify's CSS), put the addition in
   `theme/themes/<name>/append/<template>`: it is rendered and added to the end. The lock screen's layout
   belongs to root's wallpaper (the password sits between the fingers), so a theme
   with another wallpaper wants its own `hyprlock.conf`.
4. A theme may bring hooks: `theme/themes/<name>/hooks/enter` and `leave`, run by
   `theme set` on a real switch (never by `apply` or `render`), and `enter` again at
   login (`theme hook enter` in Hyprland's autostart). nekosec starts its picture
   daemon there.
5. A theme can build on another one: `base = "<name>"` in its `theme.toml`. It
   then gets the base's palette, templates and append files, and its own
   `theme.toml`, `templates/` and `append/` win where both have something. Hooks
   run for the whole chain, on enter the base first and on leave the base last.
   root-agentic is the example: one line, one extra template and two hooks.

A light theme (`mode = "light"`) works the same way: `tone()` runs from the light
`bg` to the dark `fg`, so the generated GTK theme and every template invert with it.
It also wants its own terminal colours (root's are greys made for black) and a
light icon theme. Adwaita's dim greys (disabled text, column headers) come out
softer when `bg` and `fg` are closer together than black and white.

`assets.gtk_theme` can name an installed GTK theme instead of the generated one,
and `assets.icon_theme` any installed icon theme (`build-papirus-mono.sh <colour> <name>`
builds a Papirus variant under its own name, e.g. `pink Papirus-Neko`; the
installer builds Papirus-Mono and Papirus-Neko).

### Not themed

Apps that only use the terminal's colour names follow the theme through foot's
palette: cmus, starship, fastfetch, glow (`notty`), `ls` / eza and bat. These stay
the same in every theme: the boot splash, console and login screen
(`setup-boot-style.sh`, see [Boot time](#boot-time)), the screenshot selection
(`screenshot.sh`), htop (its Monochromatic scheme), fish (not the login shell),
and Obsidian and Code-OSS, which keep their themes in their own settings.

### root, app by app

| App | Template (in `theme/templates/`) and notes |
| --- | --- |
| GTK3 / GTK4 apps | `generators/gtk.py`: Adwaita-dark recoloured to the palette (a GTK update needs `theme apply`) |
| libadwaita apps | `gtk4.css`, and `gtk-settings.ini` for GTK's own settings |
| Icons | `Papirus-Mono` (Papirus-Dark with grey folders), built into `~/.local/share/icons` by `~/.config/scripts/build-papirus-mono.sh` |
| Bar, popouts, notifications, launcher | `quickshell.json`, read by `quickshell/.../services/Theme.qml` |
| Discord | `vesktop.theme.css` (derived from rose-pine/discord, palette swapped) |
| Spotify | Ziro theme, `[theme]` scheme in `spicetify-color.ini` |
| Qt / KDE | `qt-colors.conf`, `qt5ct.conf`, `qt6ct.conf`, `kdeglobals` |
| micro | `micro.micro` |
| Terminal | `foot.ini`: Iosevka Term 13 (`ttf-iosevkaterm-nerd`), grey ANSI palette (red and yellow stay love and gold); tmux bar in `tmux.conf` |
| Shell colours | `zsh-colors.zsh`: ls, eza, completion, syntax highlighting, fzf, bat, less |
| Fonts | `fonts.conf` and the qt5ct / qt6ct font lines: Adwaita Sans and IosevkaTerm |
| Cursor | Adwaita (XCursor), from `assets.cursor_theme` for Hyprland's `env.lua` and gsettings; `~/.icons/default` (written by the installer) also names Adwaita |
| nvim | `nvim.lua`: the built-in `quiet` scheme in the palette |
| Window borders, gaps, rounding | `hypr.lua`, read by `hypr/.../lua/theme.lua` |
| Lock screen | `hyprlock.conf`: the dimmed ASCII "Creation of Adam" wallpaper, the clock above, and the password typed into the gap between the two fingers |
| Files | yazi: `yazi.toml` (generated by `generators/yazi_template.py`); Nautilus: libadwaita, so `gtk4.css` |
| btop / cava | `btop.theme`, `cava.conf` (the whole cava config) |
| Viewers | `mpv.conf`, `imv.conf` (the whole imv config), `zathurarc` (PDFs recoloured white-on-black, Ctrl+R for paper) |
| Wallpaper | `~/Pictures/Wallpapers/ascii-creation-of-adam.png` (from JaxonWright/omarchy-midnight-theme); SUPER+SHIFT+W picks another, kept across logins until the next `theme set` |

### Spotify: spicetify + adblock

Spotify is started through `~/.local/share/applications/spotify.desktop` and
`apps.lua` with `LD_PRELOAD=/usr/lib/spotify-adblock.so`. `spicetify apply`
restarts Spotify **without** that preload, so always apply with `-n` and
start Spotify yourself:

```bash
spicetify apply -n            # after changing the theme/scheme
spicetify restore backup apply -n   # after a Spotify update
```

The adblock config in `spotify-adblock/` overrides `/etc/spotify-adblock/`:
Spotify now talks to regional hosts (`gew4-spclient.spotify.com`,
`gew4-dealer.g2.spotify.com`) that the stock lists don't match, so ads got
through and the realtime "dealer" connection was blocked. Check it with:

```bash
env LD_PRELOAD=/usr/lib/spotify-adblock.so spotify | grep '^\[-\]'
```

---

## Vault

`~/Vault` is a password-protected folder (gocryptfs). Its files are stored
encrypted in `~/.vault`; `~/Vault` only exists while it is unlocked, and it
stays unlocked until `vault lock` or shutdown.

The password is a random 256-bit key that lives only in the Bitwarden entry
**Vault (gocryptfs)**, next to the gocryptfs master key for recovery. The entry
has *master password re-prompt* on, so `rbw` asks for the master password on
every unlock, even while it is otherwise unlocked. The key goes straight from
`rbw` into gocryptfs and is never shown or copied.

Unlock with `SUPER+SHIFT+V` (opens the default file manager), the Vault tile in the control
centre, or `vault`. While it is open an open-lock icon sits in the bar: a click
opens `~/Vault`, a right-click (or `vault lock`, or the tile) closes it.

One-time setup (needs `gocryptfs` and a logged-in `rbw`):

```bash
vault init
```

Then open the entry in the Bitwarden app, tick *Master password re-prompt*,
save, and run `rbw sync`.

Each machine has its own vault; nothing syncs them. On a machine without one,
`vault init` makes a new vault with the key already in the entry (Bitwarden is
only read: rbw 1.15 can't add entries on Vaultwarden 1.37) and keeps a recovery
copy of its `gocryptfs.conf` in `~/.config/vault/`.

`vault passwd` switches this machine's vault to a password you type (a password
window asks for it; scrypt logN 18), or changes that password. Before the first
switch it keeps a copy of the old `gocryptfs.conf` in `~/.config/vault/`, so the
Bitwarden key still opens the vault:
`rbw get "Vault (gocryptfs)" | gocryptfs -passfile /dev/stdin -config ~/.config/vault/gocryptfs.conf ~/.vault ~/Vault`.

`vault run <program>` starts a program with its home inside the vault
(`~/Vault/.home`): its settings, caches and history stay encrypted, Wine makes
no menu entries outside it, and `journal record` logs its windows as
"(private)".

`~/.vault` is not part of these dotfiles. Back it up like any other data; it is
encrypted, so any backup location is fine. After a reinstall, restore it and the
key is still in Bitwarden.

---

## Dubious links

`dubious [link]` (launcher: "Dubious links", "Dubious link from the clipboard") opens a throwaway Firefox for
suspicious links: the installed Firefox in a bubblewrap sandbox with an empty home in RAM, its own clipboard and no
way to your files, this machine's ports, the LAN or the tailnet. Closing it deletes everything, downloads included.
`python3 tests/test_dubious.py` proves it from the inside.

No content is blocked. A site on Cloudflare's malware and phishing list brings up a notification; Firefox's own
warning page follows about half a minute after the start. No warning does not mean a page is clean.

It shares the kernel with the system and sites see your IP address: for running a downloaded program use a virtual
machine. The filter and the nested X server run as you. Names are looked up at Cloudflare and Google, the
router's public address is only known, and so blocked, while tailscale is up, there is no sound, and JavaScript is
slower on purpose.

---

## Notes

- Machine-specific state (`fish_variables`, `micro/buffers`) is
  ignored via `.gitignore`. The patterns must be written as `*/.config/...` to
  match the stow layout — an unprefixed `.config/...` pattern anchors to the
  repo root and silently matches nothing.
- Edits go directly into `~/.config/...`, which *is* this repo via the stow
  symlinks — so just `git add`/`commit` here, no copying needed.

---

## License

MIT — see [LICENSE](LICENSE).

## Main Claude chat and threads

One Claude chat runs all the time in tmux window `main:1`, which new terminals attach to.
Work streams run as threads: named Claude sessions in their own tmux windows, started by the chat or by
hand. All of it is plain scripts in `bin/.local/bin`, usable without any agent:

| Command | What |
|---|---|
| `agentic on/off/status/restart` | the main chat and its threads; `off` stops everything and keeps the data |
| `dock show [--focus] [thread]` | switch your terminal on tmux `main` to a thread or the main chat (notification and bar clicks use `--focus`) |
| `thread start/list/show/stop/resume/model/adopt` | threads (at most 5 run); `cr` reopens what a shutdown left open |
| `thread send <name\|main> <text>` | type a message into a thread or the main chat and send it; refuses when that session is asking something or has a draft typed |
| `lead start/status/check/land/ready/gate` | a lead thread for a repo several threads build in: a local project file (`~/.local/share/agentic/projects/<project>/`), the team-ready check, landing on a local integration branch, and a pre-push gate so only the lead pushes, after a sign-off |
| `agentic-shell snapshot/leave-check` | what a theme could have started, and the check that leaving `root-agentic` leaves nothing running |
| `agentic-lock [--trial [N]]` | the lock screen of `root-agentic`, with hyprlock as the fallback (see above); `--trial` unlocks by itself after N seconds. Its log: `~/.cache/agentic/lock.log` |
| `agentic-shell workspaces` / `pin [<ws>] <thread>\|--clear` | which thread belongs to which workspace (JSON: a pin, else the folders of its windows' processes), and pinning one |
| `atlas [topic]` | a map of the machine (repos, deadlines, keybinds, tools, packages, services, sessions) |
| `atlas back` / `remind "<text>" [--due <date>]` / `drop <n>` | in the main chat, the first answer after 30 minutes away starts with what waits for you and the results you haven't been shown (a prompt hook calls it); `remind` keeps something no thread keeps, `drop` ends it (`--undo` takes the last one back) |
| `results` / `archive --before <date>` / `unarchive --last` | the result cards of finished threads, unread first; old ones move to `Results/Archive` |
| `night [--until HH:MM]` / `off` / `status` | laptop overnight mode on AC: ASUS profile Quiet, lock, screen off; ends at the `thread budget` cap's end (else 06:00) or after 20 min with every Claude session idle, then the profile goes back and it suspends, never during a build or a held `heavy.lock`. Unlocking ends it. State and log in `~/.local/state/night/`. `night on --from HH:MM [--until HH:MM] [--poweroff]` arms it for later without locking: from then on it suspends (or powers off) once every session has been idle 20 min, no build runs, the screen has been locked 20 min and no Steam game runs; at the until it just ends. Works on the PC too (no AC entry = AC, no asusctl = no profile) |
| `claude-usage report/calibrate/estimate` | Claude usage from the local transcripts, priced at API rates |
| `run-logged <cmd>` | run a command as usual and keep a clean log for Claude to read |
| `attention` | a short sound when Claude needs you (a question, a needs line, a waiting prompt); quiet at night, toggled in the control center or with `attention toggle`, per machine |
| `vault-sync` | keeps Obsidian running out of sight (virtual screen AGENT, `vault-sync.service`) so LiveSync syncs `~/Notes` while you don't use it; the launcher's Obsidian entry brings it to your workspace; `vault-sync ready` tells scheduled note writers (atlas's `moodle sync`) whether the vault has caught up |
| `session-close` | before a shutdown or reboot, stops the graphical session's services (polkit agent, portals, vault-sync, ...) while Hyprland still runs, so they exit cleanly instead of crashing when it goes (`session-close.service` holds a logind delay lock; started at login). The system half, once per machine: `sudo ~/.config/scripts/setup-clean-shutdown.sh` (sshd and syncthing may bind the Tailscale address before it exists; the NetworkManager dispatcher stays up through shutdown; `--dry-run`, `--undo`) |
| `resume-on-boot arm "<plan>"` / `disarm` / `status` | the next boot, once and for at most 3 days, logs in without a password into a locked desktop, turns `night` on and gives the main chat the plan, so power on is all it takes. The system half, once per machine: `sudo ~/.config/scripts/setup-resume-on-boot.sh` (`--dry-run`, `--undo`); after that arming needs no sudo. A root unit disarms before greetd starts, so a crash or power cut means a normal login. While armed, `atlas` and `agentic doctor` say so. Plan and log in `~/.local/share/agentic/resume-on-boot/` |
| `ssh-unlock` | load the keys from `~/.ssh/config` into the agent (also at login): passphrases from the login keyring, else a window that offers to save them; `--save` / `--forget` manage the saved ones |
| `rbw-pinentry` | rbw's pinentry: answers the database unlock from the login keyring, everything else goes to the normal pinentry; `--save` / `--forget` |
| `pwrot gen/copy/set/clear/mark/status` | rotate a website password with rbw without printing it: the new one goes into Bitwarden first (the old one stays in its history), then onto the clipboard marked sensitive so cliphist skips it, cleared after 45 s; `mark` updates a row of the account tracker named in `~/.config/pwrot/tracker` |
| `dubious [link]` / `--clip` | a throwaway sandboxed Firefox for suspicious links (see [Dubious links](#dubious-links)) |
| `file-preview <file>` | what fzf shows beside the list: pictures, PDF pages and video stills (sixel, in foot and in tmux), text, folders |
| `clip-private` | pauses the clipboard history (SUPER+SHIFT+C) while copying passwords |
| `hist-scrub` | removes shell history entries that look like passwords or tokens (dry run by default) |

Private settings (areas, the chat's rules) live in a separate private repo and are linked into
`~/.config/agentic/` and `~/.local/share/agentic/main/`.
