#!/usr/bin/env python3
"""Tests for scripts/.config/scripts/idle.sh in a throwaway HOME: swayidle, hyprctl, systemctl, playerctl and pgrep
are stubs, so nothing locks, suspends or switches a screen off.

Run: python3 tests/test_idle.py
"""
import os
import shutil
import subprocess
import tempfile
import time
import unittest

IDLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", ".config", "scripts", "idle.sh")


class IdleTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="idle-test-")
        self.calls = os.path.join(self.dir, "calls")
        self.power = os.path.join(self.dir, "power")
        bin_ = os.path.join(self.dir, "bin")
        for d in (bin_, os.path.join(self.power, "BAT0"), os.path.join(self.power, "AC0")):
            os.makedirs(d)
        log = f'echo "$(basename "$0") $*" >> {self.calls}\n'
        for name, body in {
            "swayidle": f'printf "%s\\n" "$@" > {self.dir}/swayidle-args',
            "hyprctl": log + f"[ \"$1\" = monitors ] && cat {self.dir}/monitors 2>/dev/null\nexit 0",
            "systemctl": log,
            "playerctl": f"cat {self.dir}/playing 2>/dev/null",
            "pgrep": f"[ ! -e {self.dir}/logged-out ]",
        }.items():
            with open(os.path.join(bin_, name), "w") as f:
                f.write("#!/bin/sh\n" + body + "\nexit $?\n")
            os.chmod(os.path.join(bin_, name), 0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "IDLE_"))}
        self.env.update(HOME=self.dir, XDG_RUNTIME_DIR=self.dir, IDLE_POWER_DIR=self.power, IDLE_RETRY="0.2",
                        IDLE_HOST="demo-laptop", PATH=bin_ + os.pathsep + os.environ["PATH"])
        self.charger(False)

    def tearDown(self):
        subprocess.run([IDLE, "suspend-stop"], env=self.env)
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, name, text):
        with open(os.path.join(self.dir, name), "w") as f:
            f.write(text)

    def charger(self, on):
        self.write("power/AC0/online", "1\n" if on else "0\n")

    def suspends(self):
        try:
            with open(self.calls) as f:
                return f.read().count("systemctl suspend")
        except OSError:
            return 0

    def step(self):
        """Run the step as swayidle -w does, until it returns; True when it goes on looking in the background."""
        subprocess.run([IDLE, "suspend"], env=self.env, timeout=5)
        return self.runs()

    def runs(self):
        try:
            with open(os.path.join(self.dir, "idle-suspend.pid")) as f, open(f"/proc/{f.read().strip()}/stat") as s:
                return s.read().rsplit(")", 1)[1].split()[0] != "Z"
        except OSError:
            return False

    def soon(self, what):
        end = time.time() + 10
        while not what() and time.time() < end:
            time.sleep(0.05)
        self.assertTrue(what())

    def test_it_suspends_once_the_charger_is_pulled_or_the_music_ends(self):
        self.charger(True)
        self.write("playing", "Paused\nPlaying\n")
        self.step()
        time.sleep(0.7)
        self.assertEqual(self.suspends(), 0)
        self.charger(False)
        time.sleep(0.7)
        self.assertEqual(self.suspends(), 0)                 # still plays
        self.write("playing", "Paused\n")
        self.soon(self.suspends)

    def test_input_ends_the_step(self):
        self.charger(True)
        self.assertTrue(self.step())
        subprocess.run([IDLE, "suspend-stop"], env=self.env, check=True)
        self.charger(False)
        time.sleep(0.5)
        self.assertEqual(self.suspends(), 0)
        subprocess.run([IDLE, "suspend-stop"], env=self.env, check=True)     # nothing waits: fine

    def test_the_step_ends_with_swayidle_and_does_nothing_without_a_battery(self):
        self.charger(True)
        self.assertTrue(self.step())
        self.write("logged-out", "")
        self.soon(lambda: not self.runs())
        os.remove(os.path.join(self.dir, "logged-out"))
        self.charger(False)
        os.rmdir(os.path.join(self.power, "BAT0"))
        self.assertFalse(self.step())
        self.assertEqual(self.suspends(), 0)

    def test_the_screens_go_off_but_the_agents_one(self):
        self.write("monitors", '[{"name": "DP-1"}, {"name": "HDMI-A-1"}, {"name": "AGENT"}]')
        subprocess.run([IDLE, "screens-off"], env=self.env, check=True)
        with open(self.calls) as f:
            off = [l.strip() for l in f if "dpms" in l]
        self.assertEqual(off, [f'hyprctl dispatch hl.dsp.dpms({{ action = "off", monitor = "{n}" }})'
                               for n in ("DP-1", "HDMI-A-1")])
        os.remove(self.calls)
        self.write("monitors", "")                           # no list: rather all of them than a lit lock screen
        subprocess.run([IDLE, "screens-off"], env=self.env, check=True)
        with open(self.calls) as f:
            self.assertIn('hyprctl dispatch hl.dsp.dpms({ action = "off" })', f.read())

    def start(self, host):
        subprocess.run([IDLE], env=dict(self.env, IDLE_HOST=host), check=True)
        with open(os.path.join(self.dir, "swayidle-args")) as f:
            return f.read().split("\n")

    def test_the_laptop_suspends_and_stops_on_input_the_pc_never_suspends(self):
        a = self.start("demo-laptop")
        i = a.index("900")
        self.assertEqual(a[i + 1:i + 4], [f"{IDLE} suspend", "resume", f"{IDLE} suspend-stop"])
        self.assertEqual(a[a.index("330") + 1], f"{IDLE} screens-off")
        a = self.start("bauarch-pc")
        self.assertNotIn("900", a)
        self.assertFalse([x for x in a if "suspend" in x])
        self.assertEqual(a[a.index("330") + 1], f"{IDLE} screens-off")


if __name__ == "__main__":
    unittest.main()
