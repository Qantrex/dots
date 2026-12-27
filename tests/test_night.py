#!/usr/bin/env python3
"""Tests for bin/.local/bin/night. Everything runs in a throwaway HOME with asusctl, systemctl, systemd-run,
loginctl, hyprctl, claude, thread and agentic-lock stubbed (each logs its call), so no real profile, screen,
lock, timer or suspend is touched.

Run: python3 tests/test_night.py
"""
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime

NIGHT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", ".local", "bin", "night")
# The stand-in processes `night` looks for in /proc, named per test process: tests/run has several at a time.
LOCK, GAME, BUILD = (f"{n}-{os.getpid()}" for n in ("lock", "game", "build"))
T0 = datetime(2026, 1, 5, 22, 30).timestamp()          # a Monday, 22:30 local time


class Night(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="night-test-")
        self.bin = os.path.join(self.dir, "stubbin")
        local = os.path.join(self.dir, ".local", "bin")
        os.makedirs(self.bin)
        os.makedirs(local)
        self.calls = os.path.join(self.dir, "calls")
        self.agents = os.path.join(self.dir, "agents.json")
        self.budget = os.path.join(self.dir, "budget.json")
        self.power = os.path.join(self.dir, "AC0-online")
        self.heavy = os.path.join(self.dir, "projects", "demo", "heavy.lock")
        os.makedirs(os.path.dirname(self.heavy))
        open(self.heavy, "w").close()
        log = f'echo "$(basename "$0") $*" >> {self.calls}\n'
        stubs = {
            os.path.join(self.bin, "asusctl"): log + '[ "$2" = get ] && printf "Active profile: Balanced\\n\\nAC profile '
                                                     'Performance\\n"\nexit 0',
            os.path.join(self.bin, "systemctl"): log + "exit 0",
            os.path.join(self.bin, "systemd-run"): log + "exit 0",
            os.path.join(self.bin, "loginctl"): log + "exit 0",
            os.path.join(self.bin, "hyprctl"): log + "exit 0",
            os.path.join(local, "claude"): log + f"cat {self.agents}",
            os.path.join(local, "thread"): f'f={self.budget}; [ "$1" = outages ] && f={self.dir}/outages.json; '
                                           "cat $f 2>/dev/null || echo '{}'",
            os.path.join(local, "agentic-lock"): log + "exit 0",
            os.path.join(local, "inbox"): log + "exit 0",
        }
        for path, body in stubs.items():
            with open(path, "w") as f:
                f.write("#!/bin/sh\n" + body + "\n")
            os.chmod(path, 0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("NIGHT_", "XDG_"))}
        self.env.update(HOME=self.dir, PATH=self.bin + os.pathsep + os.environ["PATH"],
                        NIGHT_STATE_DIR=os.path.join(self.dir, "state"), NIGHT_POWER_GLOB=self.power,
                        NIGHT_LOCK_GLOB=os.path.join(self.dir, "projects", "*", "heavy.lock"),
                        NIGHT_BUILD_TOOLS=BUILD, NIGHT_LOCK_WAIT="0.2", NIGHT_NOW=str(T0),
                        NIGHT_LOCK_PROCS=LOCK, NIGHT_WATCH_WAIT="2",
                        NIGHT_QS_LOCK=r"^demo-qs-lock$",                # never the real lock screen
                        NIGHT_BATTERY_GLOB=os.path.join(self.dir, "BAT*"), NIGHT_GAME_PROCS=GAME)
        self.plugged(True)
        self.sessions(busy=["demo-core"])

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def plugged(self, yes):
        with open(self.power, "w") as f:
            f.write("1\n" if yes else "0\n")

    def sessions(self, busy=(), idle=("main-chat",)):
        with open(self.agents, "w") as f:
            json.dump([{"sessionId": n, "name": n, "status": "busy"} for n in busy]
                      + [{"sessionId": n, "name": n, "status": "idle"} for n in idle]
                      + [{"sessionId": "demo-waits", "name": "demo-waits", "state": "blocked"}], f)

    def night(self, *args, at=0, ok=True):
        env = dict(self.env, NIGHT_NOW=str(T0 + at))
        r = subprocess.run([sys.executable, NIGHT, *args], capture_output=True, text=True, env=env)
        if ok and r.returncode:
            raise AssertionError(f"night {' '.join(args)} failed: {r.stderr}")
        return r

    def called(self):
        try:
            return [l.strip() for l in open(self.calls)]
        except OSError:
            return []

    def state(self):
        try:
            return json.load(open(os.path.join(self.dir, "state", "state.json")))
        except OSError:
            return None

    def last(self):
        return json.load(open(os.path.join(self.dir, "state", "last.json")))

    def test_on_battery_it_refuses_and_changes_nothing(self):
        self.plugged(False)
        r = self.night("on", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("battery", r.stderr)
        self.assertEqual([c for c in self.called() if "profile set" in c or "systemd-run" in c], [])
        self.assertIsNone(self.state())

    def test_on_sets_quiet_locks_screen_off_and_schedules_the_end_at_six(self):
        self.night()                                               # bare `night` means on
        calls = self.called()
        self.assertIn("asusctl profile set Quiet", calls)
        self.assertTrue(any("--unit night-lock" in c and c.endswith("/.local/bin/agentic-lock") for c in calls))
        self.assertFalse(any(c.startswith("loginctl") for c in calls))      # polkit wants a password for that
        self.assertFalse(any("stop night-lock" in c for c in calls))
        self.assertTrue(any(c.startswith("hyprctl dispatch hl.dsp.dpms") and '"off"' in c for c in calls))
        end = [c for c in calls if "--unit night-end" in c][0]
        self.assertIn("--on-calendar 2026-01-06 06:00:00", end)
        self.assertTrue(any("--unit night-check" in c and "*:0/5" in c for c in calls))
        self.assertTrue(any("--unit night-watch" in c and c.endswith(" watch") for c in calls))
        st = self.state()
        self.assertEqual(st["profile"], "Balanced")
        r = self.night("on")                                       # twice: says so, changes nothing
        self.assertIn("already on", r.stdout)
        self.assertEqual(sum("profile set Quiet" in c for c in self.called()), 1)

    def test_the_budget_cap_end_is_the_default_end_and_until_overrides_it(self):
        with open(self.budget, "w") as f:
            json.dump({"budget": {"until": datetime(2026, 1, 6, 5, 30).timestamp()}}, f)
        self.night()
        self.assertIn("2026-01-06 05:30:00", [c for c in self.called() if "--unit night-end" in c][0])
        self.night("off")
        open(self.calls, "w").close()
        self.night("--until", "07:15")
        self.assertIn("2026-01-06 07:15:00", [c for c in self.called() if "--unit night-end" in c][0])

    def test_dry_run_runs_only_the_reads(self):
        r = self.night("--dry-run")
        self.assertIn("would run: asusctl profile set Quiet", r.stdout)
        self.assertEqual(self.called(), ["asusctl profile get", "hyprctl monitors -j"])
        self.assertIsNone(self.state())
        self.assertFalse(os.path.exists(os.path.join(self.dir, "state", "log")))

    def test_off_restores_the_profile_and_clears_the_timers(self):
        self.night()
        open(self.calls, "w").close()
        r = self.night("off", at=600)
        self.assertIn("Balanced", r.stdout)
        calls = self.called()
        self.assertIn("asusctl profile set Balanced", calls)
        for u in ("night-end.timer", "night-check.timer", "night-watch.service"):
            self.assertIn(f"systemctl --user stop {u}", calls)
        self.assertNotIn("systemctl suspend", calls)
        self.assertIsNone(self.state())
        self.assertEqual(self.last()["how"], "night off")
        self.assertIn("Night mode is off", self.night("status").stdout)

    def test_every_session_idle_for_twenty_minutes_ends_it_early_with_suspend(self):
        self.night()
        self.night("check", at=300)                                # a thread still works
        self.assertIsNone(self.state()["idle_since"])
        self.sessions(busy=())
        self.night("check", at=600)
        self.night("check", at=600 + 19 * 60)
        self.assertNotIn("systemctl suspend", self.called())
        self.sessions(busy=["demo-core"])                          # woken in between: the count starts over
        self.night("check", at=600 + 20 * 60)
        self.assertIsNone(self.state()["idle_since"])
        self.sessions(busy=())
        self.night("check", at=3000)
        self.night("check", at=3000 + 20 * 60)
        calls = self.called()
        self.assertEqual(calls[-1], "systemctl suspend")
        self.assertIn("asusctl profile set Balanced", calls)
        self.assertLess(calls.index("asusctl profile set Balanced"), calls.index("systemctl suspend"))
        self.assertIsNone(self.state())
        self.assertTrue(self.last()["suspended"])

    def test_a_held_heavy_lock_or_a_build_holds_off_the_suspend_at_the_end(self):
        self.night()
        self.sessions(busy=())
        end = 7.5 * 3600                                           # 22:30 + 7.5 h = 06:00
        with open(self.heavy) as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            self.night("end", at=end)
            self.night("check", at=end + 300)
            self.assertNotIn("systemctl suspend", self.called())
            self.assertTrue(self.state()["end_due"])
        self.night("check", at=end + 600)                          # the check finished: now it sleeps
        self.assertEqual(self.called()[-1], "systemctl suspend")
        self.assertEqual(self.last()["how"], "the end time")

    def test_a_machine_woken_by_hand_after_the_end_stays_on(self):
        # Suspended by hand at 23:00 with night mode on, woken at 08:00: the missed end timer runs at once.
        for how in ("end", "check"):
            for build in (False, True):
                with self.subTest(how=how, build=build), open(self.heavy) as f:
                    if build:
                        fcntl.flock(f, fcntl.LOCK_EX)
                    open(self.calls, "w").close()
                    self.env["NIGHT_ASLEEP"] = "100"               # an earlier sleep in this boot
                    self.night()
                    self.sessions(busy=())
                    self.night("check", at=1500)
                    self.env["NIGHT_ASLEEP"] = str(100 + 9 * 3600)
                    self.night(how, at=9.5 * 3600)
                    self.assertNotIn("systemctl suspend", self.called())
                    self.assertIn("asusctl profile set Balanced", self.called())
                    self.assertIsNone(self.state())
                    self.assertIn("asleep", self.last()["how"])
                    self.night("check", at=9.5 * 3600 + 300)
                    self.assertNotIn("systemctl suspend", self.called())

    def test_woken_after_the_end_before_the_first_check_ran(self):
        self.env["NIGHT_ASLEEP"] = "100"
        self.night()
        self.sessions(busy=())
        self.env["NIGHT_ASLEEP"] = str(100 + 9 * 3600)
        self.night("end", at=9.5 * 3600)
        self.assertNotIn("systemctl suspend", self.called())

    def test_a_sleep_is_no_idle_time(self):
        self.env["NIGHT_ASLEEP"] = "0"
        self.night()
        self.sessions(busy=())
        self.night("check", at=1500)
        self.env["NIGHT_ASLEEP"] = str(5 * 3600)                   # woken by hand at 04:00, the end is at 06:00
        self.night("check", at=5.5 * 3600)
        self.assertNotIn("systemctl suspend", self.called())
        self.night("check", at=5.5 * 3600 + 1200)                  # 20 minutes awake and idle: now it sleeps
        self.assertEqual(self.called()[-1], "systemctl suspend")

    def test_a_night_that_slept_before_its_end_still_ends_with_a_suspend(self):
        self.env["NIGHT_ASLEEP"] = "0"
        self.night()
        self.env["NIGHT_ASLEEP"] = "3600"                          # asleep 23:00 to 00:00, a check after it
        self.night("check", at=2 * 3600)
        self.sessions(busy=())
        self.night("end", at=7.5 * 3600)
        self.assertEqual(self.called()[-1], "systemctl suspend")

    def test_a_build_tool_process_counts_as_a_build(self):
        self.night()
        self.sessions(busy=())
        tool = os.path.join(self.dir, BUILD)
        shutil.copy("/bin/sleep", tool)
        p = subprocess.Popen([tool, "30"])
        try:
            self.night("end", at=7.5 * 3600)
            self.assertNotIn("systemctl suspend", self.called())
        finally:
            p.kill()
            p.wait()
        self.night("check", at=7.5 * 3600 + 300)
        self.assertEqual(self.called()[-1], "systemctl suspend")

    def test_a_used_up_five_hour_window_keeps_it_up_until_the_reset_then_wakes_the_main_chat(self):
        reset = T0 + 3 * 3600                                      # 01:30, before the 06:00 end
        with open(self.budget, "w") as f:
            json.dump({"meter": {"5h": 100.0, "5h_at": reset}}, f)
        self.night()
        self.sessions(busy=())                                     # the limit cut every session off
        for i in range(1, 30):                                     # 10 to 145 min: up to the reset
            self.night("check", at=i * 300)
            if T0 + i * 300 >= reset:
                break
        self.assertNotIn("systemctl suspend", self.called())
        self.assertFalse(any(c.startswith("inbox") for c in self.called()))
        with open(self.budget, "w") as f:
            json.dump({"meter": {"5h": 0.0, "5h_at": reset + 5 * 3600}}, f)
        self.night("check", at=3 * 3600 + 300)                     # after the reset: one wake for the main chat
        self.night("check", at=3 * 3600 + 600)
        wakes = [c for c in self.called() if c.startswith("inbox add --wake")]
        self.assertEqual(len(wakes), 1)
        self.assertIn("5-hour window reset", wakes[0])
        self.assertNotIn("systemctl suspend", self.called())
        self.night("check", at=3 * 3600 + 900)                     # still all idle 20 min on: now it sleeps
        self.night("check", at=3 * 3600 + 900 + 20 * 60)
        self.assertEqual(self.called()[-1], "systemctl suspend")

    def test_a_5h_budget_cap_counts_as_used_up_at_its_own_percent(self):
        reset = T0 + 3 * 3600
        cap = {"kind": "stop", "meter": "5h", "percent": 90.0, "until": reset}
        with open(self.budget, "w") as f:
            json.dump({"budgets": [cap], "budget": cap, "meter": {"5h": 91.0, "5h_at": reset}}, f)
        self.night()
        self.assertIn("06:00", self.state()["until_text"])   # a 5h cap's end is not the night's
        self.sessions(busy=())
        for i in range(1, 30):
            self.night("check", at=i * 300)
            if T0 + i * 300 >= reset:
                break
        self.assertNotIn("systemctl suspend", self.called())
        with open(self.budget, "w") as f:
            json.dump({"budgets": [], "budget": None, "meter": {"5h": 0.0, "5h_at": reset + 5 * 3600}}, f)
        self.night("check", at=3 * 3600 + 300)
        wakes = [c for c in self.called() if c.startswith("inbox add --wake")]
        self.assertEqual(len(wakes), 1)
        self.assertIn("5-hour window reset", wakes[0])

    def test_under_a_5h_cap_the_night_still_sleeps(self):
        cap = {"kind": "stop", "meter": "5h", "percent": 90.0, "until": T0 + 3 * 3600}
        with open(self.budget, "w") as f:
            json.dump({"budgets": [cap], "budget": cap, "meter": {"5h": 80.0, "5h_at": T0 + 3 * 3600}}, f)
        self.night()
        self.sessions(busy=())
        self.night("check", at=300)
        self.night("check", at=300 + 20 * 60)
        self.assertEqual(self.called()[-1], "systemctl suspend")

    def test_a_cap_for_some_threads_only_holds_the_night_once_it_stopped_one(self):
        week = {"kind": "stop", "meter": "week", "percent": 50.0, "until": T0 + 4 * 3600, "only": ["/x"], "stopped": []}
        cap = {"kind": "stop", "meter": "5h", "percent": 50.0, "until": T0 + 9 * 3600, "only": ["/x"], "stopped": []}
        def budget():
            with open(self.budget, "w") as f:
                json.dump({"budgets": [week, cap], "budget": None, "meter": {"5h": 60.0, "5h_at": T0 + 3 * 3600}}, f)
        budget()
        self.night()
        self.assertIn("06:00", self.state()["until_text"])         # nor is its end the night's
        self.sessions(busy=())
        cap["stopped"] = ["a"]
        budget()
        self.night("check", at=300)
        self.night("check", at=300 + 20 * 60)
        self.assertNotIn("systemctl suspend", self.called())       # a waits for the reset
        cap["stopped"] = []
        budget()
        self.night("check", at=300 + 25 * 60)
        self.night("check", at=300 + 46 * 60)
        self.assertEqual(self.called()[-1], "systemctl suspend")   # it stopped nobody

    def test_off_during_a_running_check_does_not_bring_the_night_back(self):
        """The owner unlocks (night off) while the 5-minute check waits for `claude agents`."""
        self.night()
        claude = os.path.join(self.dir, ".local/bin/claude")
        with open(claude, "w") as f:
            f.write(f"#!/bin/sh\n{sys.executable} {NIGHT} off >/dev/null\ncat {self.agents}\n")
        self.night("check", at=300)
        self.assertEqual(self.last()["how"], "night off")
        self.assertIsNone(self.state(), "night mode is on again, with no timers left to end it")

    def test_a_second_five_hour_window_in_one_night_keeps_it_up_too(self):
        self.night()
        self.sessions(busy=())
        def meter(at):
            with open(self.budget, "w") as f:
                json.dump({"meter": {"5h": 100, "5h_at": T0 + at}}, f)
        meter(3600)
        self.night("check", at=300)                      # first window used up: held
        self.night("check", at=3600 + 180)               # reset: main chat told
        self.assertTrue(self.state()["told_5h"])
        self.sessions(busy=["demo-core"])                # the resumed threads work
        self.night("check", at=4200)
        self.sessions(busy=())                           # and use up the next window
        meter(3600 + 5 * 3600)
        self.night("check", at=2 * 3600)
        self.night("check", at=2 * 3600 + 25 * 60)
        self.assertNotIn("systemctl suspend", self.called())

    def test_claude_agents_failing_never_ends_the_night_early(self):
        self.night()
        with open(self.agents, "w") as f:
            f.write("not json")
        for i in range(1, 8):
            self.night("check", at=i * 600)
        self.assertNotIn("systemctl suspend", self.called())

    def test_unlocking_ends_night_mode_but_a_lock_that_never_came_does_not(self):
        self.night()
        open(self.calls, "w").close()
        self.night("watch")                                        # no lock within the wait: night stays on
        self.assertIsNotNone(self.state())
        lock = os.path.join(self.dir, LOCK)
        shutil.copy("/bin/sleep", lock)
        p = subprocess.Popen([lock, "30"])
        try:
            w = subprocess.Popen([sys.executable, NIGHT, "watch"], env=self.env)
            try:
                w.wait(timeout=1.5)
                self.fail("watch ended while the lock was still up")
            except subprocess.TimeoutExpired:
                pass
            self.assertIsNotNone(self.state())
            p.kill()                                               # the owner unlocks
            p.wait()
            self.assertEqual(w.wait(timeout=15), 0)
        finally:
            for proc in (p, w):
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
        self.assertIsNone(self.state())
        self.assertEqual(self.last()["how"], "unlocked")
        calls = self.called()
        self.assertIn("asusctl profile set Balanced", calls)
        self.assertNotIn("systemctl --user stop night-watch.service", calls)  # it doesn't stop itself
        self.assertNotIn("systemctl suspend", calls)

    def test_thread_tells_an_asking_thread_that_the_owner_sleeps(self):
        code = ("import importlib.machinery, sys; sys.argv = ['thread']; "
                "t = importlib.machinery.SourceFileLoader('t', sys.argv_path).load_module(); print(repr(t.night_note()))")
        thread = os.path.join(os.path.dirname(NIGHT), "thread")
        def note():
            env = dict(self.env, XDG_STATE_HOME=os.path.join(self.dir, "xdg-state"))
            r = subprocess.run([sys.executable, "-c", code.replace("sys.argv_path", repr(thread))],
                               capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            return r.stdout.strip()
        self.assertEqual(note(), "''")
        self.env["NIGHT_STATE_DIR"] = os.path.join(self.dir, "xdg-state", "night")
        self.night()
        self.assertIn("asleep until about Tue 06:00", note())

    def test_check_without_night_mode_stops_the_timers_and_nothing_else(self):
        self.night("check")
        calls = self.called()
        self.assertIn("systemctl --user stop night-check.timer", calls)
        self.assertFalse(any("asusctl" in c or c == "systemctl suspend" for c in calls))


    def spawn(self, name):
        """A stand-in process under this comm name (a lock screen, a game), killed at the end of the test."""
        exe = os.path.join(self.dir, name)
        shutil.copy("/bin/sleep", exe)
        p = subprocess.Popen([exe, "60"])
        self.addCleanup(lambda: (p.kill(), p.wait()))
        return p

    def armed(self):
        try:
            return json.load(open(os.path.join(self.dir, "state", "armed.json")))
        except OSError:
            return None

    def test_a_desktop_without_power_supply_or_asusctl_counts_as_ac_and_skips_the_profile(self):
        os.remove(self.power)
        os.remove(os.path.join(self.bin, "asusctl"))
        r = self.night("on")
        self.assertNotIn("profile", r.stdout)
        self.assertFalse(any(c.startswith("asusctl") for c in self.called()))
        self.assertIsNone(self.state()["profile"])
        self.sessions(busy=())
        self.night("check", at=300)
        self.night("check", at=300 + 20 * 60)
        self.assertEqual(self.called()[-1], "systemctl suspend")
        self.assertIn("then suspended", self.night("status").stdout)

    def test_a_laptop_on_battery_still_refuses_when_only_the_battery_entry_is_there(self):
        os.remove(self.power)
        open(os.path.join(self.dir, "BAT0"), "w").close()
        self.assertIn("battery", self.night("on", ok=False).stderr)

    def test_armed_changes_nothing_now_and_waits_for_its_start(self):
        r = self.night("on", "--from", "23:00", "--poweroff")
        self.assertIn("armed", r.stdout)
        calls = self.called()
        self.assertFalse(any("profile set" in c or "night-lock" in c or "--unit night-watch" in c or c.startswith("hyprctl")
                             for c in calls), calls)
        self.assertIn("--on-calendar 2026-01-06 06:00:00", [c for c in calls if "--unit night-end" in c][0])
        self.assertTrue(any("--unit night-check" in c for c in calls))
        self.assertIsNone(self.state())                            # thread and attention read state.json
        self.assertEqual(self.armed()["action"], "poweroff")
        self.sessions(busy=())
        lock = self.spawn(LOCK)
        self.env["NIGHT_AWAY"] = "0"
        for at in (300, 900, 1500):                                # 22:35 to 22:55: before the start
            self.night("check", at=at)
        self.assertIsNone(self.armed()["idle_since"])
        r = self.night("check", "--dry-run", at=1500)
        self.assertIn("nothing happens before", r.stdout)
        self.assertIn("armed", self.night("status").stdout)
        self.night("check", at=1800)                               # 23:00: the idle count starts
        self.night("check", at=1800 + 19 * 60)
        self.assertFalse(any(c.startswith("systemctl poweroff") for c in self.called()))
        self.night("check", at=1800 + 20 * 60)
        self.assertEqual(self.called()[-1], "systemctl poweroff")
        self.assertIsNone(self.armed())
        self.assertEqual(self.last()["ended_with"], "poweroff")
        self.assertIn("then powered off", self.night("status").stdout)
        lock.kill()

    def test_armed_never_sleeps_while_the_owner_is_here(self):
        self.night("on", "--from", "23:00")
        self.sessions(busy=())
        self.night("check", at=1800)
        for i in range(1, 6):                                      # unlocked: the owner is at the desk
            self.night("check", at=1800 + i * 600)
        self.assertNotIn("systemctl suspend", self.called())
        r = self.night("check", "--dry-run", at=1800 + 3600)
        self.assertIn("would wait: the screen is not locked", r.stdout)
        self.spawn(LOCK)                              # locked, but only just
        self.env["NIGHT_AWAY"] = "3600"
        self.night("check", at=1800 + 3900)
        self.assertNotIn("systemctl suspend", self.called())
        self.assertIn("the screen locked for 0 of 60 min", self.night("check", "--dry-run", at=1800 + 3900).stdout)
        self.env["NIGHT_AWAY"] = "0"
        game = self.spawn(GAME)                             # a Steam game: a controller isn't input
        self.night("check", at=1800 + 4200)
        self.assertNotIn("systemctl suspend", self.called())
        self.assertIn("a Steam game runs", self.night("check", "--dry-run", at=1800 + 4200).stdout)
        game.kill()
        game.wait()
        r = self.night("check", "--dry-run", at=1800 + 4500)
        self.assertIn("would suspend", r.stdout)
        self.night("check", at=1800 + 4500)
        self.assertEqual(self.called()[-1], "systemctl suspend")

    def test_armed_waits_for_working_sessions_and_says_so_and_at_the_end_just_ends(self):
        self.night("on", "--from", "23:00", "--until", "05:00", "--poweroff")
        self.spawn(LOCK)
        self.env["NIGHT_AWAY"] = "0"
        r = self.night("check", "--dry-run", at=1800)
        self.assertIn("would wait: working: demo-core", r.stdout)
        for i in range(7):
            self.night("check", at=1800 + i * 3600)
        self.night("end", at=6.5 * 3600)                           # 05:00, demo-core still works
        calls = self.called()
        self.assertFalse(any(c in ("systemctl poweroff", "systemctl suspend") for c in calls), calls)
        self.assertIsNone(self.armed())
        self.assertEqual(self.last()["how"], "the end time")
        self.assertIsNone(self.last()["ended_with"])
        log = open(os.path.join(self.dir, "state", "log")).read()
        self.assertIn("check: waits: working: demo-core", log)
        self.assertEqual(log.count("check: waits: working: demo-core"), 1)   # logged once, not every 5 min

    def outage(self, at, **d):
        with open(os.path.join(self.dir, "outages.json"), "w") as f:
            json.dump(dict({"at": T0 + at, "outage": None, "cut": {}}, **d), f)

    def test_an_outage_or_a_session_it_cut_off_is_not_idle(self):
        # 2026-12-18: three threads cut off by 9 minutes without internet counted as idle, and the PC suspended
        self.night()
        self.sessions(busy=())
        self.outage(600, outage=T0 + 500, cut={"demo-a": T0 + 550})
        self.night("check", at=600)
        for at in (900, 1800, 2700):
            self.outage(at, cut={"demo-a": T0 + 550})
            self.night("check", at=at)
        self.assertNotIn("systemctl suspend", self.called())
        self.assertIsNone(self.state()["idle_since"])
        log = open(os.path.join(self.dir, "state", "log")).read()
        self.assertIn("check: waits: no internet since 22:38 (until it goes on, at most until 01:40)", log)
        self.assertIn("check: waits: cut off by a lost connection: demo-a", log)
        self.outage(3000)                                          # continued: the 20 minutes begin now
        self.night("check", at=3000)
        self.outage(3000 + 20 * 60)
        self.night("check", at=3000 + 20 * 60)
        self.assertEqual(self.called()[-1], "systemctl suspend")

    def test_an_outage_keeps_it_up_for_three_hours_at_most(self):
        self.night()
        self.sessions(busy=())
        for at in (600, 600 + 3 * 3600 - 60, 600 + 3 * 3600, 600 + 3 * 3600 + 20 * 60):
            self.assertNotIn("systemctl suspend", self.called())
            self.outage(at, outage=T0)
            self.night("check", at=at)
        self.assertEqual(self.called()[-1], "systemctl suspend")
        self.assertEqual(open(os.path.join(self.dir, "state", "log")).read().count("no longer waiting for it"), 1)

    def test_an_old_outage_record_doesnt_count(self):
        self.night()
        self.sessions(busy=())
        self.outage(600, outage=T0)                                # the watch is off since then
        self.night("check", at=1800)
        self.night("check", at=1800 + 20 * 60)
        self.assertEqual(self.called()[-1], "systemctl suspend")

    def test_armed_off_disarms_and_on_refuses_twice(self):
        self.night("on", "--from", "23:00")
        self.assertIn("already armed", self.night("on").stdout)
        self.assertIn("disarmed", self.night("off").stdout)
        self.assertIsNone(self.armed())
        self.assertIn("Night mode is off", self.night("status").stdout)


    def test_armed_doesnt_stay_up_for_a_used_up_five_hour_window(self):
        with open(self.budget, "w") as f:
            json.dump({"meter": {"5h": 100.0, "5h_at": T0 + 3 * 3600}}, f)
        self.night("on", "--from", "23:00")
        self.sessions(busy=())
        self.spawn(LOCK)
        self.env["NIGHT_AWAY"] = "0"
        self.night("check", at=1800)
        self.night("check", at=1800 + 20 * 60)
        self.assertEqual(self.called()[-1], "systemctl suspend")
        self.assertFalse(any(c.startswith("inbox") for c in self.called()))

    def test_an_armed_night_left_over_past_its_end_is_off(self):
        self.night("on", "--from", "23:00")                        # 06:00 end, then the machine was off
        self.assertIn("Night mode is off", self.night("status", at=8 * 3600).stdout)
        self.assertIn("armed", self.night("on", "--from", "23:00", at=8 * 3600).stdout)
        self.assertIn("2026-01-07 06:00:00", [c for c in self.called() if "--unit night-end" in c][-1])

    def reboot(self):
        self.env["NIGHT_BOOT_ID"] = os.path.join(self.dir, "boot-id")
        with open(self.env["NIGHT_BOOT_ID"], "w") as f:
            f.write("another-boot\n")

    def test_a_night_the_machine_went_down_in_is_over_after_the_boot(self):
        # 2026-12-22: its timers die with the machine, so it stayed "on" for ever and a new one never began
        self.night("on")
        self.assertIn("on since", self.night("status", at=3600).stdout)       # same boot: goes on
        self.reboot()
        self.assertIn("ends with the next", self.night("status", "--dry-run", at=2 * 3600).stderr)
        self.assertIsNotNone(self.state())                                    # a dry run changes nothing
        self.assertIn("Night mode is off", self.night("status", at=2 * 3600).stdout)
        self.assertIsNone(self.state())
        self.assertEqual(self.last()["how"], "the machine went down")
        self.assertIn("asusctl profile set Balanced", self.called())
        self.assertFalse([c for c in self.called() if c in ("systemctl suspend", "systemctl poweroff")])
        self.assertIn("Night mode on:", self.night("on", at=2 * 3600).stdout)

    def test_a_reboot_ends_an_armed_night_too_and_a_build_past_the_end_does_not(self):
        self.night("on", "--from", "23:00")
        self.reboot()
        self.assertIn("Night mode is off", self.night("status", at=60).stdout)
        self.night("on", at=60)
        self.assertIn("on since", self.night("status", at=12 * 3600).stdout)  # past 06:00, but nobody ended it

    def test_the_agents_screen_stays_on(self):
        with open(os.path.join(self.bin, "hyprctl"), "w") as f:
            f.write(f'#!/bin/sh\necho "hyprctl $*" >> {self.calls}\n'
                    """[ "$1" = monitors ] && echo '[{"name": "DP-1"}, {"name": "AGENT"}]'\nexit 0\n""")
        self.night("on")
        self.assertEqual([c for c in self.called() if "dpms" in c],
                         ['hyprctl dispatch hl.dsp.dpms({ action = "off", monitor = "DP-1" })'])


if __name__ == "__main__":
    unittest.main(verbosity=2)
