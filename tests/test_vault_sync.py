"""vault-sync: Obsidian kept running out of sight so LiveSync syncs the vault, brought to my workspace by the
launcher, and the checks for `agentic doctor` and scheduled note writers. Stubs for pgrep, ps, hyprctl,
systemctl and obsidian; everything in a throwaway HOME."""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

BIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", ".local", "bin")
VS = os.path.join(BIN, "vault-sync")

CLIENTS_HIDDEN = '[{"address":"0xa1","class":"md.obsidian.Obsidian","workspace":{"name":"agent"}}]'


class VaultSyncTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.stubs = os.path.join(self.dir, "stubs")
        self.vault = os.path.join(self.dir, "Notes")
        os.makedirs(self.stubs)
        os.makedirs(os.path.join(self.vault, ".obsidian"))
        self.log = os.path.join(self.dir, "log")
        self.flag = os.path.join(self.dir, "obsidian-runs")        # exists: Obsidian "runs"; holds its age
        stubs = {
            "pgrep": f'[ -e {self.flag} ] || exit 1; echo 4242',
            "ps": f'cat {self.flag}',
            "hyprctl": f'''case "$1" in
  version) exit 0 ;;
  clients) cat {self.dir}/clients 2>/dev/null || echo "[]" ;;
  activeworkspace) echo '{{"id": 3}}' ;;
  dispatch) echo "dispatch $2" >> {self.log} ;;
esac''',
            "systemctl": f'[ -e {self.dir}/active ]',
            "obsidian": f'echo "obsidian $*" >> {self.log}',
            "getent": f'[ -e {self.dir}/dns-ok ]',
            "insync": f'[ -e {self.dir}/vault-broken ] && {{ echo Traceback >&2; echo "NameError: res" >&2; exit 1; }}; '
                      f'[ -e {self.dir}/vault-behind ] && {{ echo "vault: 1 notes differ"; exit 3; }}; exit 0',
            "pkill": f'echo "pkill $*" >> {self.log}; rm -f {self.flag}',
        }
        for name, body in stubs.items():
            with open(os.path.join(self.stubs, name), "w") as f:
                f.write("#!/bin/sh\n" + body + "\n")
            os.chmod(os.path.join(self.stubs, name), 0o755)
        self.env = {**os.environ, "HOME": self.dir, "XDG_STATE_HOME": os.path.join(self.dir, "state"),
                    "PATH": self.stubs + os.pathsep + os.environ["PATH"], "VAULT_SYNC_DIR": self.vault,
                    "WAYLAND_DISPLAY": "wayland-test", "VAULT_SYNC_EVERY": "0.2"}

    def tearDown(self):
        shutil.rmtree(self.dir)

    def run_(self, *args):
        return subprocess.run([VS, *args], capture_output=True, text=True, env=self.env, timeout=10)

    def lines(self):
        try:
            with open(self.log) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def obsidian_runs(self, seconds=600):
        with open(self.flag, "w") as f:
            f.write(f"{seconds}\n")

    def keep_for(self, seconds):
        p = subprocess.Popen([VS, "keep"], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(seconds)
        p.kill()
        p.wait()

    def test_keep_starts_obsidian_out_of_sight_and_notes_when_it_ran(self):
        self.keep_for(0.5)
        starts = [l for l in self.lines() if "exec_cmd" in l]
        self.assertTrue(starts)
        self.assertIn('workspace = "name:agent silent"', starts[0])
        self.assertLessEqual(len(starts), 3)                   # a start that never comes up isn't hammered
        self.obsidian_runs()
        before = len(self.lines())
        self.keep_for(0.5)
        self.assertEqual(len(self.lines()), before)            # running: nothing started
        self.assertTrue(os.path.exists(os.path.join(self.dir, "state", "vault-sync", "seen")))

    def test_open_brings_the_hidden_window_to_my_workspace(self):
        self.obsidian_runs()
        with open(os.path.join(self.dir, "clients"), "w") as f:
            f.write(CLIENTS_HIDDEN)
        self.assertEqual(self.run_("open").returncode, 0)
        log = self.lines()
        self.assertIn('workspace = 3, follow = false, window = "address:0xa1"', log[0])
        self.assertIn('hl.dsp.focus({ window = "address:0xa1" })', log[1])
        self.assertFalse(any(l.startswith("obsidian") for l in log))
        self.run_("open", "obsidian://open?vault=Notes")        # a link still goes to Obsidian itself
        self.assertEqual(self.lines()[-1], "obsidian obsidian://open?vault=Notes")

    def test_open_starts_it_here_when_it_isnt_running(self):
        self.run_("open")
        self.assertEqual(self.lines(), ["obsidian "])

    def test_check_warns_about_unsynced_notes_and_a_stopped_keeper(self):
        out = self.run_("check").stdout
        self.assertIn("isn't kept running", out)
        open(os.path.join(self.dir, "active"), "w").close()
        self.assertEqual(self.run_("check").stdout, "")          # nothing written in the last hour
        os.makedirs(os.path.join(self.dir, "state", "vault-sync"))
        seen = os.path.join(self.dir, "state", "vault-sync", "seen")
        open(seen, "w").close()
        t = time.time() - 600
        os.utime(seen, (t, t))
        for name in ("Game ideas.md", ".obsidian/workspace.json"):
            with open(os.path.join(self.vault, name), "w") as f:
                f.write("x")
        out = self.run_("check").stdout
        self.assertIn("Obsidian isn't running: 1 files in ~/Notes changed since", out)   # .obsidian not counted
        self.obsidian_runs()
        self.assertEqual(self.run_("check").stdout, "")

    def test_ready_only_after_obsidian_has_caught_up(self):
        r = self.run_("ready")
        self.assertEqual(r.returncode, 1)
        self.assertIn("isn't running", r.stderr)
        self.obsidian_runs(30)
        r = self.run_("ready")
        self.assertEqual(r.returncode, 1)
        self.assertIn("started 30s ago", r.stderr)
        self.obsidian_runs(300)
        self.assertEqual(self.run_("ready").returncode, 0)

    def test_keep_waits_for_the_server_name_before_starting(self):
        os.makedirs(os.path.join(self.dir, ".config", "vault-sync"))
        with open(os.path.join(self.dir, ".config", "vault-sync", "server"), "w") as f:
            f.write("couch.example\n")
        self.waits_for_dns()

    def test_the_server_name_can_come_from_the_shared_insync_config(self):
        os.makedirs(os.path.join(self.dir, ".config", "insync"))
        with open(os.path.join(self.dir, ".config", "insync", "config.json"), "w") as f:
            json.dump({"vault_server": "couch.example"}, f)
        self.waits_for_dns()

    def waits_for_dns(self):
        self.keep_for(0.5)
        self.assertFalse([l for l in self.lines() if "exec_cmd" in l])     # no DNS yet: Obsidian not started
        open(os.path.join(self.dir, "dns-ok"), "w").close()
        self.keep_for(0.5)
        self.assertTrue([l for l in self.lines() if "exec_cmd" in l])

    def behind_setup(self, clients):
        os.makedirs(os.path.join(self.dir, ".config", "insync"))
        open(os.path.join(self.dir, ".config", "insync", "config.json"), "w").close()
        open(os.path.join(self.dir, "vault-behind"), "w").close()
        with open(os.path.join(self.dir, "clients"), "w") as f:
            f.write(clients)
        self.env["VAULT_SYNC_CHECK_EVERY"] = "1"
        self.obsidian_runs()

    def test_a_vault_that_stays_behind_restarts_obsidian_out_of_sight_once(self):
        self.behind_setup(CLIENTS_HIDDEN)
        self.assertEqual(self.run_("ready").returncode, 1)                 # behind: no note writing
        self.keep_for(4)
        log = self.lines()
        self.assertEqual(sum(l.startswith("pkill") for l in log), 1)       # once, then the 30-min gap
        self.assertTrue([l for l in log if "exec_cmd" in l])

    def test_the_same_difference_restarts_obsidian_only_once_a_new_one_again(self):
        self.behind_setup(CLIENTS_HIDDEN)
        self.env["VAULT_SYNC_RESTART_GAP"] = "0"
        os.makedirs(os.path.join(self.dir, "state", "vault-sync"))
        done = os.path.join(self.dir, "state", "vault-sync", "restarted")
        with open(done, "w") as f:
            f.write("vault: 1 notes differ\n")
        self.keep_for(1.5)
        self.assertFalse([l for l in self.lines() if l.startswith("pkill")])
        with open(done, "w") as f:
            f.write("vault: 2 notes differ\n")
        self.keep_for(1.5)
        self.assertEqual(sum(l.startswith("pkill") for l in self.lines()), 1)

    def test_a_failed_check_is_neither_behind_nor_up_to_date(self):
        self.behind_setup(CLIENTS_HIDDEN)
        open(os.path.join(self.dir, "active"), "w").close()
        r = self.run_("ready")
        self.assertIn("is behind", r.stderr)
        self.assertEqual(self.run_("check").stdout, "")
        open(os.path.join(self.dir, "vault-broken"), "w").close()
        r = self.run_("ready")
        self.assertEqual(r.returncode, 1)
        self.assertIn("the check failed: NameError: res", r.stderr)
        self.assertNotIn("is behind", r.stderr)
        self.assertIn("the check fails: NameError: res", self.run_("check").stdout)
        self.keep_for(1.5)
        self.assertFalse([l for l in self.lines() if l.startswith("pkill")])       # no restart for a broken check

    def test_insync_is_found_without_local_bin_in_the_path_and_missing_is_a_failure(self):
        self.behind_setup(CLIENTS_HIDDEN)
        self.env["PATH"] = self.stubs + ":/usr/bin"                 # like the service
        local = os.path.join(self.dir, ".local", "bin")
        os.makedirs(local)
        os.rename(os.path.join(self.stubs, "insync"), os.path.join(local, "insync"))
        self.assertIn("is behind", self.run_("ready").stderr)
        os.remove(os.path.join(local, "insync"))
        self.assertIn("the check failed", self.run_("ready").stderr)

    def test_no_restart_while_obsidian_is_on_my_workspace(self):
        self.behind_setup('[{"address":"0xa1","class":"md.obsidian.Obsidian","workspace":{"name":"3"}}]')
        self.keep_for(1.5)
        self.assertFalse([l for l in self.lines() if l.startswith("pkill")])


if __name__ == "__main__":
    unittest.main()
