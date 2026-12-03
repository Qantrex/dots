#!/usr/bin/env python3
"""Tests for scripts/.config/scripts/larp.sh: on, off, double press, closed by hand, and what it restores.

Run: python3 tests/test_larp.py

hyprctl is a stand-in that keeps windows, workspace and wallpapers in a JSON file, so the real desktop is never
touched.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

LARP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", ".config", "scripts", "larp.sh")

HYPRCTL = r'''#!/usr/bin/env python3
import fcntl, json, os, re, sys
path = os.environ["FAKE_HYPR"]
lock = open(path + ".lock", "w"); fcntl.flock(lock, fcntl.LOCK_EX)
d = json.load(open(path))
a = sys.argv[1:]
if a[0] == "clients": print(json.dumps(d["clients"]))
elif a[0] == "activeworkspace": print(json.dumps({"name": d["ws"]}))
elif a[:2] == ["hyprpaper", "listactive"]:
    for m, f in d["paper"].items(): print(f"{m}: {f}")
elif a[:2] == ["hyprpaper", "wallpaper"]:
    m, f = a[2].split(",", 1); d["paper"][m] = f
elif a[0] == "dispatch":
    c = a[1]
    if m := re.search(r"--app-id=(\S+)", c):
        d["n"] += 1; ws = re.search(r'workspace = "(\S+) silent"', c)[1]
        d["clients"].append({"class": m[1], "address": hex(d["n"]), "workspace": ws, "cmd": c})
    elif m := re.search(r'window.close.*address:(\w+)', c):
        d["clients"] = [x for x in d["clients"] if x["address"] != m[1]]
    elif m := re.search(r'focus\(\{ workspace = "?(?:name:)?([^" ]+)', c): d["ws"] = m[1]
    else: sys.exit("unknown dispatch " + c)
json.dump(d, open(path, "w"))
'''
TOOLS = ["sh", "tty-clock", "cbonsai", "btop", "asciiquarium", "pipes.sh", "cava"]
OWN = {"class": "firefox", "address": "0xf", "workspace": "2"}


class LarpTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="larp-test-")
        self.bin = os.path.join(self.dir, "bin")
        os.makedirs(self.bin)
        os.makedirs(os.path.join(self.dir, "run"))
        self.fake = os.path.join(self.dir, "hypr.json")
        self.pic = os.path.join(self.dir, "showcase.png")
        open(self.pic, "w").close()
        self.write({"ws": "3", "n": 0, "clients": [OWN], "paper": {"eDP-1": "/w/mine.png", "AGENT": "/w/mine.png"}})
        self.tool("hyprctl", HYPRCTL)
        for t in ["bash", "jq", "flock", "grep", "sed", "head", "wc", "sleep", "readlink", "dirname", "rm", "python3",
                  "env"]:
            os.symlink(shutil.which(t), os.path.join(self.bin, t))
        for t in TOOLS:
            self.tool(t, "#!/bin/sh\n")
        self.env = {"PATH": self.bin, "HOME": self.dir, "XDG_RUNTIME_DIR": os.path.join(self.dir, "run"),
                    "FAKE_HYPR": self.fake, "LARP_WALLPAPER": self.pic}

    def tearDown(self):
        shutil.rmtree(self.dir)

    def tool(self, name, text):
        p = os.path.join(self.bin, name)
        with open(p, "w") as f:
            f.write(text)
        os.chmod(p, 0o755)

    def write(self, d):
        with open(self.fake, "w") as f:
            json.dump(d, f)

    def read(self):
        with open(self.fake) as f:
            return json.load(f)

    def larp(self, *args, **env):
        return subprocess.run([LARP, *args], env={**self.env, **env}, capture_output=True, text=True, timeout=20)

    def names(self):
        return [c["class"] for c in self.read()["clients"]]

    def test_on_and_off_restore_everything(self):
        before = self.read()
        self.larp()
        d = self.read()
        self.assertEqual(len(d["clients"]), 7)
        self.assertEqual(d["ws"], "larp")
        self.assertEqual(d["paper"], {"eDP-1": self.pic, "AGENT": "/w/mine.png"})
        self.assertEqual(self.larp("status").stdout.strip(), "on")
        self.larp()
        d = self.read()
        self.assertEqual((d["ws"], d["clients"], d["paper"]), (before["ws"], before["clients"], before["paper"]))
        self.assertEqual(self.larp("status").stdout.strip(), "off")

    def test_double_press_opens_one_set(self):
        # Two at once: either the second is dropped, or it ran after the first and ended it again.
        a = [subprocess.Popen([LARP], env=self.env) for _ in range(2)]
        for p in a:
            p.wait(20)
        self.assertIn(len(self.names()), (1, 7))
        if len(self.names()) == 7:
            self.larp()
        self.assertEqual(self.read()["clients"], [OWN])
        self.assertEqual(self.read()["paper"]["eDP-1"], "/w/mine.png")

    def test_window_closed_by_hand(self):
        self.larp()
        d = self.read()
        d["clients"] = [c for c in d["clients"] if c["class"] != "larp-btop"]
        self.write(d)
        self.larp("closed")   # others are left: nothing happens
        self.assertEqual(len(self.names()), 6)
        self.larp()
        self.assertEqual(self.read()["clients"], [OWN])

    def test_last_window_closed_by_hand_restores(self):
        self.larp()
        d = self.read()
        d["clients"] = [OWN]
        self.write(d)
        self.larp("closed")
        self.assertEqual((self.read()["ws"], self.read()["paper"]["eDP-1"]), ("3", "/w/mine.png"))
        self.assertEqual(self.larp("status").stdout.strip(), "off")

    def test_wallpaper_picked_meanwhile_and_other_workspace_stay(self):
        self.larp()
        d = self.read()
        d["paper"]["eDP-1"], d["ws"] = "/w/new.png", "5"
        self.write(d)
        self.larp()
        self.assertEqual((self.read()["ws"], self.read()["paper"]["eDP-1"]), ("5", "/w/new.png"))

    def test_missing_programs_are_skipped(self):
        for t in ("tty-clock", "asciiquarium"):
            os.remove(os.path.join(self.bin, t))
        self.larp()
        self.assertNotIn("larp-clock", self.names())
        toy = next(c for c in self.read()["clients"] if c["class"] == "larp-toy")
        self.assertIn("pipes.sh", toy["cmd"])

    def test_test_workspace_leaves_focus_and_wallpaper(self):
        before = self.read()
        self.larp(LARP_WS="11")
        d = self.read()
        self.assertEqual((d["ws"], d["paper"]), (before["ws"], before["paper"]))
        self.assertEqual({c["workspace"] for c in d["clients"][1:]}, {"11"})
        self.larp(LARP_WS="11")
        self.assertEqual(self.read()["clients"], [OWN])


if __name__ == "__main__":
    sys.exit(unittest.main())
