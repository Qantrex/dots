#!/usr/bin/env python3
"""Keeps the desktop and games from being swapped out first. Needs root, except for status and --dry-run.

    desktop-memory.py on       protect SIZE of memory of the login session, now and after every boot
    desktop-memory.py off      take that back
    desktop-memory.py status   what is protected, and how much of Hyprland is swapped out

Why: Hyprland does everything in one thread. When it touches memory that was swapped out, each fetch
costs about 0.1 ms, even from compressed swap in RAM. On 2026-12-26 about 1260 of them in a row froze the
picture for 184 ms in the middle of an osu! map. MemoryLow makes the kernel take memory from everything
else first (browser, jobs in tmux, services); it is no hard limit, so it can't cause an out-of-memory kill.
"""
import os, re, subprocess, sys, time

SIZE = "6G"          # an evening with osu! peaked at 3.7 GB in RAM and 1.7 GB in swap
FILES = {
    "/etc/systemd/system/user.slice.d/50-desktop-memory.conf": "Slice",
    "/etc/systemd/system/user-.slice.d/50-desktop-memory.conf": "Slice",
    "/etc/systemd/system/session-.scope.d/50-desktop-memory.conf": "Scope",
}
DRY = "--dry-run" in sys.argv


def do(*cmd):
    print("+", *cmd)
    if not DRY:
        subprocess.run(cmd, check=True)


def hyprland():
    r = subprocess.run(["pgrep", "-ox", "Hyprland"], capture_output=True, text=True)
    return r.stdout.strip()


def units(pid):
    """the slices and the session Hyprland runs in, from the outside in"""
    path = open(f"/proc/{pid}/cgroup").read().strip().split(":")[2].strip("/").split("/")
    if len(path) != 3 or not re.fullmatch(r"session-\w+\.scope", path[2]):
        sys.exit(f"unexpected place for Hyprland: {path}")
    return path


def swapped(pid):
    return int(re.search(r"VmSwap:\s+(\d+)", open(f"/proc/{pid}/status").read())[1]) // 1024


def fetch(pid):
    """bring the private memory of a program back into RAM in small steps, so that it doesn't have to wait for it"""
    page, n = os.sysconf("SC_PAGE_SIZE"), 0
    with open(f"/proc/{pid}/maps") as f:
        areas = [l.split() for l in f]
    with open(f"/proc/{pid}/pagemap", "rb", buffering=0) as pm, open(f"/proc/{pid}/mem", "rb", buffering=0) as mem:
        for a in areas:
            if a[1][3] != "p" or a[1][0] != "r" or a[-1].startswith(("[v", "/dev/")):
                continue
            start, end = (int(x, 16) for x in a[0].split("-"))
            for at in range(start, end, page * 512):
                pm.seek(at // page * 8)
                entries = pm.read(min(512, (end - at) // page) * 8)
                for i in range(len(entries) // 8):
                    if entries[i * 8 + 7] & 0x40:          # bit 62: swapped out
                        try:
                            mem.seek(at + i * page)
                            mem.read(1)
                        except (OSError, ValueError):
                            continue
                        n += 1
                        if n % 16 == 0:
                            time.sleep(0.002)
    return n


def status(pid):
    for i, u in enumerate(path := units(pid)):
        low, now = (open("/sys/fs/cgroup/" + "/".join(path[:i + 1]) + "/memory." + f).read().strip() for f in ("low", "current"))
        print(f"{u}: protected {int(low) >> 20 if low != 'max' else low} MB, uses {int(now) >> 20} MB")
    print(f"Hyprland: {swapped(pid)} MB swapped out")
    print("after a boot:", "on" if all(map(os.path.exists, FILES)) else "off")


def main():
    what = next((a for a in sys.argv[1:] if not a.startswith("-")), "")
    if what not in ("on", "off", "status"):
        sys.exit(__doc__)
    pid = hyprland()
    if not pid and what != "off":
        sys.exit("Hyprland isn't running")
    path_now = units(pid) if pid else []       # stops here, before any change, when it runs somewhere unexpected
    if what != "status":
        if os.geteuid() and not DRY:
            sys.exit("needs root: sudo " + " ".join(sys.argv))
        for path, kind in FILES.items():
            print(("write " if what == "on" else "remove ") + path)
            if DRY:
                continue
            if what == "on":
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as f:
                    f.write(f"# from desktop-memory.py; undo: desktop-memory.py off\n[{kind}]\nMemoryLow={SIZE}\n")
            elif os.path.exists(path):
                os.remove(path)
                if not os.listdir(os.path.dirname(path)):
                    os.rmdir(os.path.dirname(path))
        do("systemctl", "daemon-reload")
        for u in path_now:
            do("systemctl", "set-property", "--runtime", u, "MemoryLow=" + (SIZE if what == "on" else "0"))
        if what == "on" and not DRY:
            print(f"fetched {fetch(pid)} pages of Hyprland back into RAM")
    if pid:
        status(pid)


if __name__ == "__main__":
    main()
