#!/usr/bin/env python3
"""Tests for bin/.local/bin/resume-on-boot and its system half, scripts/.config/scripts/setup-resume-on-boot.sh.
Everything runs in a throwaway folder: the setup installs below RESUME_PREFIX, the boot step runs from there, and
hyprctl, hyprlock, pgrep, tmux, night, inbox and the rest are stubs that log their calls. No sudo, no real greetd.

Run: python3 tests/test_resume_on_boot.py
"""
import json
import os
import shutil
import subprocess
import tempfile
import time
import tomllib
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
TOOL = os.path.join(ROOT, "bin", ".local", "bin", "resume-on-boot")
SETUP = os.path.join(ROOT, "scripts", ".config", "scripts", "setup-resume-on-boot.sh")
CONFIG = '[terminal]\nvt = 1\n\n[default_session]\ncommand = "greeter"\nuser = "greeter"\n'


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="resume-test-")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.root = os.path.join(self.dir, "root")
        self.put("root/etc/greetd/config.toml", CONFIG)
        os.makedirs(os.path.join(self.root, "run"))
        self.flag = os.path.join(self.root, "var/lib/resume-on-boot/arm/flag")
        self.run_dir = os.path.join(self.root, "run/resume-on-boot")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "RESUME_"))}
        self.env["RESUME_PREFIX"] = self.root

    def put(self, path, text, mode=0o644):
        path = os.path.join(self.dir, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, mode)
        return path

    def setup_(self, *args):
        return subprocess.run([SETUP, *args], env=self.env, capture_output=True, text=True, timeout=30)

    def tree(self):
        return sorted(os.path.relpath(os.path.join(d, f), self.root) for d, _, fs in os.walk(self.root) for f in fs)


class SystemHalf(Base):
    def boot(self):
        """One boot: /run is empty, then the unit's condition, then the boot step."""
        shutil.rmtree(os.path.join(self.root, "run"))
        os.makedirs(os.path.join(self.root, "run"))
        if not os.path.exists(self.flag):
            return ""
        r = subprocess.run([os.path.join(self.root, "usr/local/lib/resume-on-boot/boot-step")],
                           capture_output=True, text=True, timeout=30)
        return r.stdout + r.stderr

    def arm(self, age=0):
        with open(self.flag, "w"):
            pass
        os.utime(self.flag, (time.time() - age,) * 2)

    def autologin(self):
        return os.path.exists(os.path.join(self.run_dir, "greetd.env"))

    def test_dry_run_changes_nothing(self):
        before = self.tree()
        r = self.setup_("--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.tree(), before)

    def test_install_twice_and_undo(self):
        old = self.put("root/etc/systemd/system/greetd-autologin-revert.service", "[Unit]\n")
        before = [f for f in self.tree() if "revert" not in f]
        self.assertEqual(self.setup_().returncode, 0)
        self.assertFalse(os.path.exists(old))
        second = self.setup_()
        self.assertNotIn("wrote", second.stdout)
        self.assertEqual(self.setup_("--undo").returncode, 0)
        self.assertEqual(self.tree(), before)

    def test_refuses_when_the_machine_already_logs_in_by_itself(self):
        self.put("root/etc/greetd/config.toml", CONFIG + '[initial_session]\ncommand = "x"\n')
        before = self.tree()
        self.assertEqual(self.setup_().returncode, 1)
        self.assertEqual(self.tree(), before)

    def test_one_boot_only(self):
        self.setup_()
        self.boot()
        self.assertFalse(self.autologin())
        self.arm()
        self.assertIn("into a locked session", self.boot())
        self.assertFalse(os.path.exists(self.flag))
        with open(os.path.join(self.run_dir, "greetd.env")) as f:
            path = f.read().strip().split("=", 1)[1]
        with open(path, "rb") as f:
            conf = tomllib.load(f)
        with open(os.path.join(self.root, "etc/greetd/config.toml")) as f:
            self.assertEqual(f.read(), CONFIG)
        session = conf.pop("initial_session")
        self.assertEqual(conf, tomllib.loads(CONFIG))
        self.assertEqual(session["user"], subprocess.run(["id", "-un"], capture_output=True, text=True).stdout.strip())
        self.assertIn("--locked-cmd", session["command"])
        self.boot()
        self.assertFalse(self.autologin())

    def test_refuses_old_flags_links_and_a_second_greetd_start(self):
        self.setup_()
        self.arm(age=3 * 86400 + 60)
        self.assertIn("3 days at most", self.boot())
        self.assertFalse(self.autologin() or os.path.lexists(self.flag))
        os.symlink("/etc/passwd", self.flag)
        self.assertIn("no plain file", self.boot())
        self.assertFalse(self.autologin() or os.path.lexists(self.flag))
        self.arm()
        self.put("root/run/greetd.run", "")
        r = subprocess.run([os.path.join(self.root, "usr/local/lib/resume-on-boot/boot-step")], capture_output=True, text=True)
        self.assertIn("already ran", r.stdout)
        self.assertFalse(self.autologin() or os.path.lexists(self.flag))

    def test_a_flag_that_cannot_be_removed_means_no_autologin(self):
        self.setup_()
        os.makedirs(os.path.join(self.flag, "x"))
        self.assertIn("could not remove", self.boot())
        self.assertFalse(self.autologin())

    def test_systemd_accepts_the_units(self):
        self.setup_()
        units = os.path.join(self.root, "etc/systemd/system")
        shutil.copy("/usr/lib/systemd/system/greetd.service", units)
        r = subprocess.run(["systemd-analyze", "verify", os.path.join(units, "resume-on-boot.service"),
                            os.path.join(units, "greetd.service")], capture_output=True, text=True, timeout=30,
                           env={**self.env, "SYSTEMD_UNIT_PATH": units + ":/usr/lib/systemd/system"})
        self.assertEqual((r.returncode, r.stderr.strip()), (0, ""))


class UserHalf(Base):
    def setUp(self):
        super().setUp()
        self.setup_()
        self.calls = os.path.join(self.dir, "calls")
        self.locked = self.put("locked", "true")
        self.boot_id = self.put("boot_id", "boot-1\n")
        self.inbox = os.path.join(self.dir, ".local/state/agentic/inbox.jsonl")
        log = f'echo "$(basename "$0") $*" >> {self.calls}\n'
        for name, body in {
            "stubs/hyprctl": f'[ "$1" = locked ] && cat {self.locked}; exit 0',
            "stubs/hyprlock": f"[ -e {self.dir}/nolock ] || echo true > {self.locked}",
            "stubs/pgrep": f'grep -q true {self.locked}', "stubs/tmux": "exit 0", "stubs/loginctl": "exit 0",
            "stubs/busctl": "case \"$*\" in *ReadAlias*) echo 'o \"/c/login\"' ;; *) echo 'b true' ;; esac",
            "stubs/ssh-add": "exit 1",
            ".local/bin/night": "exit 0",
            ".local/bin/inbox": f'[ -e {self.dir}/noinbox ] && exit 1; mkdir -p $(dirname {self.inbox})\n'
                                f'key=$(printf "%s\\n" "$@" | sed -n "s/^--key=//p")\n'
                                f'[ "$1" = add ] && printf \'{{"key": "%s", "shown": false}}\\n\' "$key" > {self.inbox}\n'
                                f'[ "$1" = flush ] && sed -i s/false/true/ {self.inbox}\nexit 0',
        }.items():
            self.put(name, "#!/bin/sh\n" + log + body + "\n", 0o755)
        self.env.update(HOME=self.dir, PATH=os.path.join(self.dir, "stubs") + os.pathsep + os.environ["PATH"],
                        RESUME_ARM_DIR=os.path.dirname(self.flag), RESUME_MARKER=os.path.join(self.run_dir, "autologin"),
                        RESUME_BOOT_ID=self.boot_id, RESUME_LOCK_WAIT="1", RESUME_MAIN_WAIT="1", RESUME_POLL="0.05")

    def tool(self, *args, **kw):
        return subprocess.run([TOOL, *args], env=self.env, capture_output=True, text=True, timeout=30, **kw)

    def called(self):
        try:
            with open(self.calls) as f:
                return f.read()
        except OSError:
            return ""

    def next_boot(self, auto):
        self.put("boot_id", "boot-2\n")
        if auto:
            os.unlink(self.flag)
            self.put("root/run/resume-on-boot/autologin", "")

    def last(self):
        return json.loads(self.tool("status", "--json").stdout)["last"]["result"]

    def test_arm_status_check_disarm(self):
        self.assertEqual(self.tool("check").stdout, "")
        r = self.tool("arm", "go on with the demo")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(self.flag))
        self.assertEqual(os.path.getsize(self.flag), 0)
        self.assertIn("go on with the demo", self.tool("status").stdout)
        self.assertIn("armed until", self.tool("check").stdout)
        self.assertIn("Replaced", self.tool("arm", "-", input="other plan").stdout)
        self.tool("disarm")
        self.assertFalse(os.path.exists(self.flag))
        self.assertIn("Not armed", self.tool("status").stdout)
        self.assertEqual(self.tool("check").stdout, "")

    def test_arm_without_a_plan_or_the_system_half(self):
        self.assertNotEqual(self.tool("arm").returncode, 0)
        self.assertNotEqual(self.tool("arm", "  ").returncode, 0)
        self.assertFalse(os.path.exists(self.flag))
        self.setup_("--undo")
        r = self.tool("arm", "x")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("setup-resume-on-boot.sh", r.stderr)
        self.assertIsNone(json.loads(self.tool("status", "--json").stdout)["plan"])

    def test_a_flag_without_a_plan_and_an_expired_one_are_named(self):
        with open(self.flag, "w"):
            pass
        self.assertIn("there is no plan", self.tool("check").stdout)
        os.utime(self.flag, (time.time() - 4 * 86400,) * 2)
        self.assertIn("more than 3 days ago", self.tool("check").stdout)

    def test_login_without_a_plan_or_in_the_same_boot_does_nothing(self):
        self.tool("login")
        self.tool("arm", "x")
        self.tool("login")
        self.assertEqual(self.called(), "")
        self.assertTrue(os.path.exists(self.flag))

    def test_armed_boot_checks_the_lock_first_and_delivers_once(self):
        self.tool("arm", "go on with the demo")
        self.next_boot(auto=True)
        r = self.tool("login")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        calls = self.called().splitlines()
        self.assertEqual(calls[0], "hyprctl locked")
        order = [next(i for i, c in enumerate(calls) if c.startswith(p)) for p in
                 ("hyprctl", "tmux", "night on", "inbox add --wake")]
        self.assertEqual(order, sorted(order))
        add = next(c for c in calls if c.startswith("inbox add"))
        for part in ("go on with the demo", "screen locked", "night mode on", "keyring locked", "has no keys"):
            self.assertIn(part, add)
        self.assertNotIn("hyprlock ", self.called())
        self.assertEqual(self.last(), "delivered to the main chat")
        os.unlink(self.calls)
        self.tool("login")
        self.assertEqual(self.called(), "")

    def test_an_open_session_gets_a_lock(self):
        self.tool("arm", "x")
        self.next_boot(auto=True)
        self.put("locked", "false")
        self.tool("login")
        self.assertIn("hyprlock", self.called())
        self.assertIn("night on", self.called())
        self.assertNotIn("hl.dsp.exit", self.called())

    def test_no_lock_ends_the_session(self):
        self.tool("arm", "x")
        self.next_boot(auto=True)
        self.put("locked", "false")
        self.put("nolock", "")
        self.tool("login")
        self.assertIn("hl.dsp.exit()", self.called())
        self.assertNotIn("night on", self.called())
        self.assertIn("inbox add --long alert", self.called())
        self.assertIn("session was ended", self.last())

    def test_no_night(self):
        self.tool("arm", "--no-night", "x")
        self.next_boot(auto=True)
        self.tool("login")
        self.assertNotIn("night on", self.called())
        self.assertIn("night mode off (not asked for)", self.called())

    def test_the_plan_stays_when_the_inbox_fails(self):
        self.tool("arm", "x")
        self.next_boot(auto=True)
        self.put("noinbox", "")
        self.tool("login")
        self.assertIsNotNone(json.loads(self.tool("status", "--json").stdout)["plan"])

    def test_a_normal_login_reports_the_plan_and_disarms(self):
        self.tool("arm", "go on with the demo")
        self.next_boot(auto=False)                          # the flag is still there: the system half never ran
        self.tool("login")
        self.assertFalse(os.path.exists(self.flag))
        self.assertIn("system half did not run", self.last())
        self.assertIn("was not run", self.called())
        self.assertNotIn("night", self.called())
        self.assertNotIn("--wake", self.called())


if __name__ == "__main__":
    unittest.main()
