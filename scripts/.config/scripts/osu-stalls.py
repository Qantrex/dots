#!/usr/bin/env python3
"""Notes what happened when osu! hangs for a moment. Only reads /proc and osu!'s own log.

    osu-stalls.py            wait for osu!, record until this is stopped
    osu-stalls.py show [n]   the last n stalls (20)

While a map runs it looks 50 times a second at osu!'s draw and update threads and at the way of the
picture to the screen: osu!'s Wayland thread, Hyprland and the graphics card's interrupts. When one
of them gets (almost) nothing done for STALL_MS, it writes one JSON line to ~/.local/state/osu-stalls/stalls.jsonl:
the threads' state and faults, which threads of osu! and which programs used the processor,
waits for processor, disk and memory, and how late this script itself woke up. One "map" line
per map says how many stalls it had, so that a quiet map is on record too.
"""
import glob, json, os, subprocess, sys, time
from collections import deque

STEP = 0.02
STALL_MS = 60          # shorter hitches are normal scheduling noise at this resolution
# Fewer than this many per second means the picture stands still. Measured in a map on 2026-12-26,
# lowest 20 ms: Hyprland 2200, Wayland thread 1750, interrupts 1500 per second.
ALIVE = {"Hyprland": 500, "Wayland": 400, "Graphics": 400}
OUT = os.path.expanduser("~/.local/state/osu-stalls/stalls.jsonl")
LOGS = os.path.expanduser("~/.local/share/osu/logs/*.runtime.log")
TICK = os.sysconf("SC_CLK_TCK")


def read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:          # the thread or program has ended
        return ""


def stat(path):
    """name, state, major faults, processor seconds"""
    s = read(path)
    if not s:
        return None
    name, rest = s[s.index("(") + 1:s.rindex(")")], s[s.rindex(")") + 2:].split()
    return name, rest[0], int(rest[9]), (int(rest[11]) + int(rest[12])) / TICK


def sched(path):
    """nanoseconds on the processor, nanoseconds waiting for it, times it got to run"""
    v = read(path).split()
    return tuple(map(int, v)) if len(v) == 3 else None


def interrupts():
    n = 0
    for line in read("/proc/interrupts").splitlines():
        if "nvidia" in line:
            n += sum(int(v) for v in line.split()[1:] if v.isdigit())
    return n


def desktop(path):
    """Hyprland's major faults and its processor time in ms, in its own code and in the kernel"""
    s = read(path + "/stat")
    f = s[s.rindex(")") + 2:].split() if s else [0] * 13
    return int(f[9]), int(f[11]) * 1000 // TICK, int(f[12]) * 1000 // TICK


def unpacked():
    """pages fetched back from compressed swap in RAM and from the disk, whole system"""
    v = dict(line.split() for line in read("/proc/vmstat").splitlines())
    return int(v.get("zswpin", 0)), int(v.get("pswpin", 0))


def pressure():
    out = {}
    for k in ("cpu", "io", "memory"):
        line = read(f"/proc/pressure/{k}").split("\n")[0]
        out[k] = int(line.rsplit("=", 1)[1]) if "total=" in line else 0
    return out


def find(name):
    for p in filter(str.isdigit, os.listdir("/proc")):
        if read(f"/proc/{p}/comm").strip() == name:
            return p


def table(paths):
    return {p: s for p in paths if (s := stat(p + "/stat"))}


def used(old, new, n=6):
    """who used the processor or fetched memory from disk between two tables"""
    rows = []
    for p, s in new.items():
        o = old.get(p) or (s[0], "", s[2], s[3])
        if s[3] - o[3] > 0.005 or s[2] > o[2]:
            rows.append((round((s[3] - o[3]) * 1000), s[2] - o[2], s[0], p.rsplit("/", 1)[1]))
    return [dict(ms=a, faults=b, name=c, id=d) for a, b, c, d in sorted(rows, reverse=True)[:n]]


def newest_log():
    """logs are named after the second they were made in"""
    return max(glob.glob(LOGS), key=lambda p: int(os.path.basename(p).split(".")[0]), default=None)


def ready(pid):
    """osu! has its own log and all its threads, which takes it a few seconds after the start"""
    boot = int(read("/proc/stat").split("btime ")[1].split()[0])
    try:
        began = boot + int(read(f"/proc/{pid}/stat").rsplit(")", 1)[1].split()[19]) / TICK
    except (IndexError, ValueError):
        return False
    log = newest_log()
    return time.time() - began > 10 and bool(log) and int(os.path.basename(log).split(".")[0]) >= began - 2


class Log:
    """follows osu!'s newest log to know whether a map is running"""
    def __init__(self):
        self.path, self.pos, self.playing = newest_log(), 0, False
        self.poll()

    def poll(self):
        with open(self.path, "rb") as f:
            f.seek(self.pos)
            data = f.read()
        data = data[:data.rfind(b"\n") + 1]
        self.pos += len(data)
        for line in data.splitlines():
            if b"started via call to StartGameplayClock" in line:
                self.playing = True
            elif b"stopped via call to StopGameplayClock" in line or b"exit from SoloPlayer" in line or b"suspended SoloPlayer" in line:
                self.playing = False


def in_front():
    """the window in front; osu! slows itself down when it isn't"""
    try:
        out = subprocess.run(["hyprctl", "-j", "activewindow"], capture_output=True, text=True, timeout=1).stdout
        return json.loads(out).get("class")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def slowed_itself(row):
    """osu! goes down to about 60 steps a second when another window has the focus: long, asleep by its own timer, desktop fine"""
    return (row["peak_ms"] > 500 and "Update" in row["still"] and "Hyprland" not in row["still"]
            and row["state"]["Update"]["in_kernel"] == "hrtimer_nanosleep")


def write(row):
    with open(OUT, "a") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def record(pid):
    base = f"/proc/{pid}/task"
    main = {}
    for t in os.listdir(base):
        n = read(f"{base}/{t}/comm")
        if n.startswith(("Draw", "Update")):
            main[n.split()[0]] = f"{base}/{t}"
    if len(main) < 2:
        return
    for t in os.listdir(base):
        if read(f"{base}/{t}/comm").startswith("wl_event_thread"):
            main.setdefault("Wayland", f"{base}/{t}")
    if hypr := find("Hyprland"):
        main["Hyprland"] = f"/proc/{hypr}/task/{hypr}"
    card = interrupts()
    desk, pages = desktop(main.get("Hyprland", "")), unpacked()
    log, history = Log(), deque(maxlen=50)
    prev = {k: sched(p + "/schedstat") for k, p in main.items()}
    faults = {k: stat(p + "/stat")[2] for k, p in main.items()}
    watched = [*main, "Graphics"] if card else [*main]
    quiet = dict.fromkeys(watched, 0.0)    # how long each of them has done nothing
    threads = table(glob.glob(base + "/*"))
    programs = table(glob.glob("/proc/[0-9]*"))
    t_threads = t_programs = t_log = last = time.monotonic()
    press, open_stall, held, was, count, began = pressure(), None, None, False, 0, last
    while os.path.exists(base):
        time.sleep(STEP)
        now = time.monotonic()
        gap, last = now - last, now
        if now - t_log > 0.25:
            log.poll()
            t_log = now
            if held and (log.playing != was or now - held[0] > 1):
                # osu! hangs or slows down at the end of a map: on record, but not counted
                if log.playing != was:
                    held[1]["kind"] = "end"
                else:
                    count += 1
                write(held[1])
                held = None
            if log.playing != was:
                open_stall = None
                if was:
                    write({"kind": "map", "end": time.strftime("%F %T"), "seconds": round(now - began), "stalls": count})
                was, count, began = log.playing, 0, now
                quiet = dict.fromkeys(watched, 0.0)
        if not log.playing:
            time.sleep(0.2)
            last = time.monotonic()
            prev = {k: sched(p + "/schedstat") or prev[k] for k, p in main.items()}
            card = interrupts()
            desk, pages = desktop(main.get("Hyprland", "")), unpacked()
            continue
        sample = {"late_ms": round((gap - STEP) * 1000, 1)}
        for k, p in main.items():
            c = sched(p + "/schedstat")
            if not c:
                return
            ran, runs = (c[0] - prev[k][0]) / 1e6, c[2] - prev[k][2]
            sample[k] = {"ran_ms": round(ran, 1), "waited_ms": round((c[1] - prev[k][1]) / 1e6, 1), "runs": runs}
            prev[k] = c
            still = runs < gap * ALIVE[k] if k in ALIVE else ran < gap * 1000 * 0.02
            quiet[k] = quiet[k] + gap if still else 0.0
        if "Graphics" in quiet:
            c = interrupts()
            sample["Graphics"], card = c - card, c
            quiet["Graphics"] = quiet["Graphics"] + gap if sample["Graphics"] < gap * ALIVE["Graphics"] else 0.0
        # since the last look: Hyprland's faults, ms in its own code, ms in the kernel; pages unpacked, pages from disk
        d, u = desktop(main.get("Hyprland", "")), unpacked()
        sample["swap"], desk, pages = [b - a for a, b in zip(desk + pages, d + u)], d, u
        history.append(sample)
        if open_stall is not None:
            open_stall["during"].append(sample["swap"])
        worst = max(quiet.values())
        if open_stall is None and (worst * 1000 >= STALL_MS or sample["late_ms"] >= STALL_MS):
            open_stall = {"kind": "stall", "at": time.strftime("%F %T") + f".{int(time.time() * 1000) % 1000:03d}",
                          "still": [], "during": [], "in_map_s": round(now - began, 1), "peak_ms": 0, "before": list(history)[-15:],
                          "state": {k: dict(state=(s := stat(p + "/stat"))[1], faults_since_look=s[2] - faults[k],
                                            in_kernel=read(p + "/wchan")) for k, p in main.items()}}
        if open_stall is not None:
            open_stall["still"] = sorted({*open_stall["still"], *(k for k, q in quiet.items() if q * 1000 >= STALL_MS)})
            open_stall["peak_ms"] = max(open_stall["peak_ms"], round(worst * 1000), round(sample["late_ms"]))
            if worst == 0:
                p2 = pressure()
                new_t, new_p = table(glob.glob(base + "/*")), table(glob.glob("/proc/[0-9]*"))
                open_stall |= {"osu_threads": used(threads, new_t), "osu_over_s": round(now - t_threads, 2),
                               "programs": used(programs, new_p), "programs_over_s": round(now - t_programs, 2),
                               "system_waits_ms": {k: round((p2[k] - press[k]) / 1000, 1) for k in p2},
                               "hyprland": stat(f"/proc/{hypr}/stat") if hypr else None}
                open_stall["in_front"] = in_front()
                if held:
                    write(held[1])
                    count += 1
                    held = None
                if slowed_itself(open_stall):
                    write(open_stall | {"kind": "slow"})
                else:
                    held = (now, open_stall)
                threads, programs, press, open_stall = new_t, new_p, p2, None
                t_threads = t_programs = now
                last = time.monotonic()
        elif now - t_threads > 1:
            threads, press, t_threads = table(glob.glob(base + "/*")), pressure(), now
            faults = {k: threads.get(p, (0, 0, faults[k]))[2] for k, p in main.items()}
            if now - t_programs > 5:
                programs, t_programs = table(glob.glob("/proc/[0-9]*")), now
            last = time.monotonic()


def show(n):
    if not os.path.exists(OUT):
        sys.exit("nothing recorded yet")
    for line in open(OUT).read().splitlines()[-n:]:
        r = json.loads(line)
        if r["kind"] == "map":
            print(f"{r['end']}  map of {r['seconds']} s, {r['stalls']} stalls")
        else:
            what = {"stall": "STALL", "slow": "osu! slowed itself down (another window had the focus?), not counted:"}.get(
                r["kind"], "at the end of a map, not counted:")
            print(f"{r['at']}  {what} {r['peak_ms']} ms in {', '.join(r.get('still', [])) or 'the whole system'}, in front {r.get('in_front')}, waits {r['system_waits_ms']}, {r['state']}")
            if r.get("during"):
                a = [sum(c) for c in zip(*r["during"], *(b["swap"] for b in r["before"][-4:]))]
                print(f"    Hyprland: {a[0]} faults, {a[1]} ms own code, {a[2]} ms kernel; system: {a[3]} pages unpacked, {a[4]} from disk")
            print("    osu!: ", *(f"{x['name']} {x['ms']}ms/{x['faults']}f" for x in r["osu_threads"]), sep="  ")
            print("    other:", *(f"{x['name']} {x['ms']}ms/{x['faults']}f" for x in r["programs"]), sep="  ")


if __name__ == "__main__":
    if sys.argv[1:2] == ["show"]:
        show(int(sys.argv[2]) if len(sys.argv) > 2 else 20)
        sys.exit()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    while True:
        if (pid := find("osu!")) and ready(pid):
            record(pid)
        time.sleep(5)
