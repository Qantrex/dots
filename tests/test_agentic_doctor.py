"""`agentic doctor` names every hook that settings.json lost. Run: python3 tests/test_agentic_doctor.py"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

AGENTIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", ".local", "bin", "agentic")
MISSING = """#!/bin/sh
[ -e "$HOME/broken" ] && { echo "jq: error" >&2; exit 2; }
[ ! -e "$HOME/missing" ] || cat "$HOME/missing"
"""


class Doctor(unittest.TestCase):
    """Its own HOME, and stand-ins for whatever would look at the real desktop."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="doctor-test-")
        bin_ = os.path.join(self.home, ".local", "bin")
        self.cc = os.path.join(self.home, "Projects", "claude-config")
        for d in (bin_, self.cc, os.path.join(self.home, ".claude")):
            os.makedirs(d)
        for t in ("tmux", "systemctl", "pgrep", "ssh-unlock", "hyprctl", "notify-send"):
            self.script(os.path.join(bin_, t), "#!/bin/sh\n")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTIC_", "CLAUDE", "XDG_", "TMUX"))}
        self.env.update(HOME=self.home, PATH=bin_ + ":" + os.environ["PATH"])
        self.settings({})

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def script(self, path, text):
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, 0o755)

    def settings(self, data):
        with open(os.path.join(self.home, ".claude", "settings.json"), "w") as f:
            json.dump(data, f)

    def hooks(self, word="hook"):
        r = subprocess.run([AGENTIC, "doctor"], env=self.env, capture_output=True, text=True, timeout=30)
        return [l for l in r.stdout.splitlines() if word in l]

    def test_a_guard_that_is_gone_is_named(self):
        self.script(os.path.join(self.cc, "hooks-missing.sh"), MISSING)
        self.assertEqual(self.hooks(), [])
        with open(os.path.join(self.home, "missing"), "w") as f:
            f.write("PreToolUse\tBash\tguard.sh\nStop\t*\tpython3 -I ask.py\n")
        out = self.hooks()
        self.assertEqual(len(out), 2)
        self.assertIn("guard.sh at PreToolUse (Bash)", out[0])
        self.assertIn("python3 -I ask.py at Stop (*)", out[1])

    def test_unreadable_settings_and_hooks_turned_off_are_said(self):
        self.script(os.path.join(self.cc, "hooks-missing.sh"), MISSING)
        self.settings({"disableAllHooks": True})
        self.assertIn("all hooks are off", self.hooks()[0])
        open(os.path.join(self.home, "broken"), "w").close()
        self.assertIn("can't compare the hooks", self.hooks()[0])

    def test_a_ci_guard_that_is_not_the_first_gh_is_said(self):
        said = lambda: [l for l in self.hooks("CI guard") if "isn't the first gh" in l]
        self.script(os.path.join(self.cc, "hooks-missing.sh"), MISSING)
        self.assertEqual(said(), [])                    # this machine has no such guard
        os.makedirs(os.path.join(self.cc, "bin"))
        self.script(os.path.join(self.cc, "bin", "gh"), "#!/bin/sh\n")
        self.assertEqual(len(said()), 1)
        os.symlink(os.path.join(self.cc, "bin", "gh"), os.path.join(self.home, ".local", "bin", "gh"))
        self.assertEqual(said(), [])

    def test_without_the_config_repo_the_guards_are_looked_for_by_name(self):
        out = "\n".join(self.hooks())
        for h in ("main-start.sh", "ci-budget.sh", "ask-guard.py", "thread-home-guard.sh"):
            self.assertIn(h, out)


if __name__ == "__main__":
    unittest.main()
