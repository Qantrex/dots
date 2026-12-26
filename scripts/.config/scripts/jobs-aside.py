#!/usr/bin/env python3
"""Keep background jobs off half the processor while a game runs.

Called by game-mode.sh (gamemode's start/end hook). `on` pins everything that runs in tmux (the Claude
threads and what they start) to one half of the cores, `off` lets it use all of them again. Children inherit
the pin, so a job started in the middle of a game stays there too. A fixed set of threads is better than a
CPU quota: with a quota a job fills every core for part of each 100 ms and then stops, which a game feels.
The half follows the L3 cache where there are two, so the game has the other cache for itself.

Not covered: Docker containers, systemd services, and a game started from inside tmux (it would be pinned too).

Usage: jobs-aside.py on | off | status
"""
import glob
import os
import sys

CGROUPS = f"/sys/fs/cgroup/user.slice/user-{os.getuid()}.slice/user@{os.getuid()}.service/tmux-spawn-*.scope"
CPU = "/sys/devices/system/cpu"


def read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def half(topology):
    """The threads of the second half of the cores, from {cpu: (L3 id, core id)}."""
    cores = sorted(set(topology.values()))
    keep = set(cores[len(cores) - len(cores) // 2:])
    return {cpu for cpu, core in topology.items() if core in keep}


def topology():
    found = {}
    for path in glob.glob(f"{CPU}/cpu[0-9]*"):
        core = read(f"{path}/topology/core_id")
        if core:
            package = int(read(f"{path}/topology/physical_package_id") or 0)
            l3 = int(read(f"{path}/cache/index3/id") or 0)
            found[int(path.rsplit("cpu", 1)[1])] = (package, l3, int(core))
    return found


def job_threads():
    """Every thread in a tmux window, and the tmux server, whose new windows inherit its pin."""
    pids = {p for g in glob.glob(CGROUPS) for f in glob.glob(f"{g}/**/cgroup.procs", recursive=True)
            for p in read(f).split()}
    for path in glob.glob("/proc/[0-9]*/comm"):
        if read(path) == "tmux: server":
            pids.add(path.split("/")[2])
    return {int(t) for p in pids for t in (os.listdir(f"/proc/{p}/task") if os.path.isdir(f"/proc/{p}/task") else [])}


def move(old, new):
    """Threads that may use `old` get `new`. Repeats for children that were born in between."""
    moved = 0
    for _ in range(5):
        changed = 0
        for tid in job_threads():
            try:
                if os.sched_getaffinity(tid) == old:
                    os.sched_setaffinity(tid, new)
                    changed += 1
            except OSError:
                pass  # it ended, or isn't ours
        moved += changed
        if not changed:
            break
    return moved


def main():
    cpus = topology()
    everything, aside = set(cpus), half(cpus)
    if not aside:
        return 0  # one core, nothing to split
    command = sys.argv[1] if len(sys.argv) == 2 else ""
    if command == "on":
        print(f"jobs-aside: {move(everything, aside)} threads now on {sorted(aside)}")
    elif command == "off":
        print(f"jobs-aside: {move(aside, everything)} threads back on every core")
    elif command == "status":
        masks = []
        for tid in job_threads():
            try:
                masks.append(os.sched_getaffinity(tid))
            except OSError:
                pass
        print(f"{sum(m == aside for m in masks)} of {len(masks)} threads aside on {sorted(aside)}")
    else:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
