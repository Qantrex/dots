"""attention: the short sound when Claude needs the owner, its toggle, and run-logged's prompt watcher. A stub
pw-play logs instead of playing; everything runs in a throwaway HOME."""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

BIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", ".local", "bin")
ATTENTION = os.path.join(BIN, "attention")
SOUNDS = os.path.join(BIN, "..", "share", "attention")


class AttentionTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.state = os.path.join(self.dir, "state")
        self.stubs = os.path.join(self.dir, "stubs")
        os.makedirs(self.stubs)
        self.played = os.path.join(self.dir, "played")
        for tool, body in {"pw-play": f'echo "$*" >> {self.played}',
                           "notify-send": "exit 0", "qs": "exit 0",
                           "setsid": '[ "$1" = -f ] && shift; exec "$@"'}.items():
            with open(os.path.join(self.stubs, tool), "w") as f:
                f.write("#!/bin/sh\n" + body + "\n")
            os.chmod(os.path.join(self.stubs, tool), 0o755)
        self.env = {**os.environ, "HOME": self.dir, "XDG_STATE_HOME": self.state,
                    "PATH": self.stubs + os.pathsep + os.environ["PATH"], "ATTENTION_SOUNDS": SOUNDS}
        self.env.pop("ATTENTION_SOUND", None)

    def tearDown(self):
        shutil.rmtree(self.dir)

    def run_(self, *args):
        r = subprocess.run([ATTENTION, *args], capture_output=True, text=True, env=self.env, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def plays(self):
        try:
            with open(self.played) as f:
                return len(f.read().splitlines())
        except OSError:
            return 0

    def age(self, path, seconds):
        t = time.time() - seconds
        os.utime(path, (t, t))

    def test_one_sound_per_wait_and_one_per_burst(self):
        self.run_("ring", "thread-demo")
        self.assertEqual(self.plays(), 1)
        with open(self.played) as f:
            self.assertRegex(f.read(), r"--volume 1\.30 .*/two-tone\.oga")        # the default: two-tone at 130 %
        self.age(os.path.join(self.state, "attention", "last"), 60)
        self.run_("ring", "thread-demo")                     # the same thing still waits: quiet
        self.assertEqual(self.plays(), 1)
        self.run_("ring", "session-1")                       # something else, after the gap: sounds
        self.assertEqual(self.plays(), 2)
        self.run_("clear", "thread-demo")
        self.run_("ring", "thread-demo")                     # a new wait, but within 45 s of the last sound
        self.assertEqual(self.plays(), 2)
        self.age(os.path.join(self.state, "attention", "last"), 60)
        self.run_("clear", "thread-demo")
        self.run_("ring", "thread-demo")
        self.assertEqual(self.plays(), 3)
        k = os.path.join(self.state, "attention", "rung", "thread-demo")
        self.age(k, 7300)                                    # never cleared: again after 2 h
        self.age(os.path.join(self.state, "attention", "last"), 60)
        self.run_("ring", "thread-demo")
        self.assertEqual(self.plays(), 4)

    def test_tone_and_volume_are_settings_of_this_machine(self):
        self.assertIn("two-tone (chosen)", self.run_("tone"))
        self.run_("tone", "knock")                          # chosen, and played once as a sample
        self.run_("volume", "80")
        self.assertEqual(self.run_("volume").strip(), "80")
        self.assertIn("knock (chosen)", self.run_("tone"))
        with open(os.path.join(self.state, "attention", "tone")) as f:
            self.assertEqual(f.read().strip(), "knock")
        self.run_("ring", "thread-demo")
        with open(self.played) as f:
            last = f.read().splitlines()[-1]
        self.assertRegex(last, r"--volume 0\.80 .*/knock\.oga")
        bad = subprocess.run([ATTENTION, "tone", "nope"], capture_output=True, text=True, env=self.env)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("knock (chosen)", self.run_("tone"))  # a wrong name changes nothing
        bad = subprocess.run([ATTENTION, "volume", "300"], capture_output=True, text=True, env=self.env)
        self.assertEqual(bad.returncode, 1)
        self.assertIn('"tooltip":"Attention sound: on (knock, 80 %)', self.run_("status"))

    def test_off_and_night_mode_are_quiet(self):
        self.assertEqual(self.run_("get").strip(), "on")     # on by default
        self.run_("off")
        self.assertEqual(self.run_("get").strip(), "off")
        self.assertEqual(json.loads(self.run_("status"))["alt"], "off")
        self.run_("ring", "a")
        self.assertEqual(self.plays(), 0)
        self.run_("toggle")                                  # on again, with one sample
        self.assertEqual(self.run_("get").strip(), "on")
        self.assertEqual(self.plays(), 1)
        os.makedirs(os.path.join(self.state, "night"))
        with open(os.path.join(self.state, "night", "state.json"), "w") as f:
            f.write("{}")
        self.run_("ring", "b")
        self.assertEqual(self.plays(), 1)
        self.assertIn("night mode", json.loads(self.run_("status"))["tooltip"])
        with open("/proc/sys/kernel/random/boot_id") as f:
            boot = f.read().strip()
        for boot_id, plays in ((boot, 1), ("an-earlier-boot", 2)):       # the machine went down: that night is over
            with open(os.path.join(self.state, "night", "state.json"), "w") as f:
                json.dump({"boot_id": boot_id}, f)
            self.run_("ring", "c" + boot_id[:2])
            self.assertEqual(self.plays(), plays)


class RunLoggedPromptTest(unittest.TestCase):
    """run-logged rings once when the command waits at a prompt, and not for plain output."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        local = os.path.join(self.dir, ".local", "bin")
        os.makedirs(local)
        self.rung = os.path.join(self.dir, "rung")
        with open(os.path.join(local, "attention"), "w") as f:
            f.write(f'#!/bin/sh\necho "$*" >> {self.rung}\n')
        os.chmod(os.path.join(local, "attention"), 0o755)
        self.env = {**os.environ, "HOME": self.dir, "XDG_CACHE_HOME": os.path.join(self.dir, "cache")}

    def tearDown(self):
        shutil.rmtree(self.dir)

    def rings(self, cmd):
        subprocess.run([os.path.join(BIN, "run-logged"), "sh", "-c", cmd], env=self.env, capture_output=True,
                       stdin=subprocess.DEVNULL, timeout=30)
        try:
            with open(self.rung) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def test_a_prompt_rings_once(self):
        r = self.rings('printf "Continue? [y/N] "; sleep 9; echo')
        self.assertEqual(len(r), 1)
        self.assertTrue(r[0].startswith("ring run-logged-"))

    def test_plain_output_does_not_ring(self):
        self.assertEqual(self.rings('echo building; sleep 7; echo done'), [])


if __name__ == "__main__":
    unittest.main()
