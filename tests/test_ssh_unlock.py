#!/usr/bin/env python3
"""Tests for bin/.local/bin/ssh-unlock with a throwaway key, agent and HOME. secret-tool and zenity are stubs, so the
real keyring is never asked and no window opens.

Run: python3 tests/test_ssh_unlock.py
"""
import os
import shutil
import subprocess
import tempfile
import unittest

UNLOCK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", ".local", "bin", "ssh-unlock")


class SshUnlockTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ssh-unlock-")
        self.calls, self.saved = os.path.join(self.dir, "calls"), os.path.join(self.dir, "saved")
        self.key = os.path.join(self.dir, "demo_key")
        bin_ = os.path.join(self.dir, "bin")
        os.makedirs(bin_)
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "demo-right", "-C", "demo", "-f", self.key],
                       check=True)
        with open(os.path.join(self.dir, "config"), "w") as f:
            f.write(f"Host demo\n  IdentityFile {self.key}\n")
        for name, body in {
            "secret-tool": f'echo "$1" >> {self.calls}\n'
                           f'case "$1" in lookup) cat {self.saved};; clear) rm -f {self.saved};; esac',
            "zenity": f'echo "zenity" >> {self.calls}\nexit 1',        # the owner cancels
        }.items():
            with open(os.path.join(bin_, name), "w") as f:
                f.write("#!/bin/sh\n" + body + "\n")
            os.chmod(os.path.join(bin_, name), 0o755)
        self.sock = os.path.join(self.dir, "agent")
        self.agent = subprocess.Popen(["ssh-agent", "-D", "-a", self.sock], stdout=subprocess.DEVNULL)
        while not os.path.exists(self.sock):
            self.assertIsNone(self.agent.poll())
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("SSH_", "XDG_"))}
        self.env.update(HOME=self.dir, SSH_UNLOCK_CONFIG=os.path.join(self.dir, "config"), SSH_AUTH_SOCK=self.sock,
                        PATH=bin_ + os.pathsep + os.environ["PATH"])

    def tearDown(self):
        self.agent.kill()
        self.agent.wait()
        shutil.rmtree(self.dir, ignore_errors=True)

    def unlock(self, saved, **env):
        with open(self.saved, "w") as f:
            f.write(saved)
        r = subprocess.run([UNLOCK, "--login"], capture_output=True, text=True, env={**self.env, **env}, timeout=30,
                           stdin=subprocess.DEVNULL)
        try:
            with open(self.calls) as f:
                return r, f.read().split()
        except OSError:
            return r, []

    def test_the_saved_passphrase_loads_the_key(self):
        r, calls = self.unlock("demo-right")
        self.assertEqual((r.returncode, calls), (0, ["lookup"]), r.stderr)
        self.assertIn("demo", subprocess.run(["ssh-add", "-l"], env=self.env, capture_output=True, text=True).stdout)

    def test_without_an_agent_nothing_is_deleted_or_asked(self):
        r, calls = self.unlock("demo-right", SSH_AUTH_SOCK=os.path.join(self.dir, "none"))
        self.assertEqual((r.returncode, calls), (1, []))
        self.assertIn("no ssh agent answers", r.stderr)
        self.assertTrue(os.path.exists(self.saved))

    def test_a_right_passphrase_stays_when_ssh_add_fails(self):
        ask = os.path.join(self.dir, "ask")
        with open(ask, "w") as f:
            f.write("#!/bin/sh\necho lock\n")
        os.chmod(ask, 0o755)
        subprocess.run(["ssh-add", "-x"], env={**self.env, "SSH_ASKPASS": ask, "SSH_ASKPASS_REQUIRE": "force"},
                       stdin=subprocess.DEVNULL, capture_output=True, check=True)      # a locked agent takes no key
        r, calls = self.unlock("demo-right")
        self.assertEqual((r.returncode, calls), (1, ["lookup"]), r.stderr)
        self.assertTrue(os.path.exists(self.saved))

    def test_a_right_passphrase_stays_when_the_key_file_is_too_open(self):
        os.chmod(self.key, 0o644)
        r, calls = self.unlock("demo-right")
        self.assertEqual((r.returncode, calls), (1, ["lookup"]), r.stderr)
        self.assertTrue(os.path.exists(self.saved))

    def test_a_wrong_passphrase_is_removed_and_asked_again(self):
        r, calls = self.unlock("demo-wrong")
        self.assertEqual((r.returncode, calls), (1, ["lookup", "clear", "zenity"]), r.stderr)
        self.assertFalse(os.path.exists(self.saved))


if __name__ == "__main__":
    unittest.main()
