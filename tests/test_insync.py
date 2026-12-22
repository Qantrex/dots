"""insync: the ignores it writes, the manifest, the compare behind the arrival line, and when the tick tells the
main chat. Everything in a throwaway HOME; Syncthing's state and the inbox are stubbed."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from importlib.machinery import SourceFileLoader

BIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", ".local", "bin")
INSYNC = os.path.join(BIN, "insync")


def _load(path):
    import importlib.util
    spec = importlib.util.spec_from_loader("insync_t", SourceFileLoader("insync_t", path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load(home):
    os.environ.update({"INSYNC_CONF": os.path.join(home, "conf"), "INSYNC_LOCAL": os.path.join(home, "local"),
                       "INSYNC_CACHE": os.path.join(home, "cache"), "INSYNC_ME": "lap",
                       "INSYNC_ST_HOME": os.path.join(home, "st")})
    m = _load(INSYNC)
    m.HOME = home
    m.AGENTIC = os.path.join(home, "agentic")
    m.CLAUDE_PROJECTS = os.path.join(home, ".claude", "projects")
    return m


def touch(path, text="x", mtime=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    if mtime:
        os.utime(path, (mtime, mtime))


class InsyncTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.m = load(self.home)
        self.conf = {"hub": "hub", "vault": "Notes",
                     "hosts": {"lap": {"label": "laptop", "addr": "10.0.0.1"},
                               "pc": {"label": "PC", "addr": "10.0.0.2"},
                               "hub": {"addr": "10.0.0.3"}},
                     "folders": [{"id": "school", "path": "School", "ignore": ["_archive", "Big [old]"]}]}
        self.m.save_conf(self.conf)
        self.told = []
        self.m.inbox = lambda text, wake=False: self.told.append(text)
        self.st = {"folders": {"insync": {"state": "idle"}, "school": {"state": "idle"}},
                   "connected": {"hub": True, "pc": False}}
        self.m.syncthing_state = lambda c: self.st
        self.m.packages = lambda: ["git", "vim"]

    def tearDown(self):
        shutil.rmtree(self.home)

    def school(self, rel=""):
        return os.path.join(self.home, "School", rel)

    def test_ignores_leave_out_repos_worktrees_and_the_configured_folders(self):
        os.makedirs(self.school("SEW/game/.git"))
        touch(self.school("ITP/.worktrees/fix/.git"), "gitdir: ../x")        # a worktree: .git is a file
        touch(self.school("ITP/notes.md"))
        os.makedirs(self.school("_archive/old/.git"))                        # inside a leave-out: not walked
        f = self.m.folder_list(self.m.load_conf())[1]
        pats = self.m.ignore_patterns(f)
        self.assertIn("/SEW/game", pats)
        self.assertIn("/ITP/.worktrees/fix", pats)
        self.assertIn("/Big \\[old\\]", pats)                                # escaped for Syncthing
        self.assertNotIn("/_archive/old", pats)
        self.assertTrue(self.m.write_ignores(f))
        self.assertFalse(self.m.write_ignores(f))                            # unchanged: not rewritten
        self.assertIn("/SEW/game\n", open(self.school(".stignore")).read())

    def test_manifest_lists_only_what_syncthing_carries(self):
        touch(self.school("a.md"))
        touch(self.school("Big [old]/b.md"))
        touch(self.school("x/node_modules/c.js"))
        touch(self.school(".stversions/a~1.md"))
        touch(self.school(".syncthing.a.md.tmp"))
        os.makedirs(self.school("repo/.git"))
        touch(self.school("repo/d.md"))
        man = self.m.build_manifest(self.m.load_conf())
        self.assertEqual(sorted(man["folders"]["school"]["files"]), ["a.md"])

    def test_compare_tells_missing_from_newer_here(self):
        t0 = 1_000_000
        theirs = {"a": [1, t0], "b": [2, t0], "c": [3, t0], "repo/x": [1, t0], "d": [4, t0 + 50]}
        mine = {"a": [1, t0], "b": [9, t0 + 500], "d": [4, t0 - 100], "e": [1, t0 - 10], "f": [1, t0 + 500]}
        behind, extra = self.m.compare_files(mine, theirs, t0 + 100, ["/repo"], [])
        self.assertEqual(behind, ["c", "d"])          # c missing, d older here; b changed here after their check
        self.assertEqual(extra, ["e"])                # f is new here, after their check

    def write_peer(self, man, at, seen=None):
        os.makedirs(self.m.SHARED_STATE, exist_ok=True)
        self.m.write_json(os.path.join(self.m.SHARED_STATE, "pc.json"), {**man, "at": at})
        if seen:
            self.m.write_json(os.path.join(self.m.SHARED_STATE, "pc.seen.json"), {"at": seen})

    def test_arrival_line_in_step_and_not(self):
        touch(self.school("a.md"), mtime=1_000_000)
        touch(os.path.join(self.home, "Notes", "n.md"), "note", mtime=1_000_000)
        c = self.m.load_conf()
        mine = self.m.build_manifest(c)
        now = int(time.time())
        self.write_peer({**mine, "packages": ["git", "vim", "steam"]}, now - 3600, seen=now - 60)
        res = self.m.evaluate(c, mine)
        self.assertTrue(res["ok"], res["line"])
        self.assertTrue(res["line"].startswith("In step with the PC as of " + time.strftime("%H:%M", time.localtime(now - 60))))
        self.assertIn("1 packages of the PC not installed here", res["line"])
        theirs = json.loads(json.dumps(mine))
        theirs["folders"]["school"]["files"]["new.pdf"] = [5, now - 120]
        theirs["vault"]["n.md"] = ["0000", now - 120]
        self.write_peer(theirs, now - 120)
        self.st["connected"]["hub"] = False
        res = self.m.evaluate(c, mine)
        self.assertFalse(res["ok"])
        self.assertIn("school: 1 files from the PC missing or older here (new.pdf)", res["line"])
        self.assertIn("vault: 1 notes differ", res["line"])
        self.assertIn("hub unreachable", res["line"])

    def vault(self):
        """`insync vault`: its exit code and what it printed."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "argv", ["insync", "vault"]), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            try:
                self.m.main()
                return 0, out.getvalue()
            except SystemExit as e:
                return e.code or 0, out.getvalue() + err.getvalue()

    def test_vault_tells_in_step_behind_and_a_failed_check_apart(self):
        code, said = self.vault()
        self.assertEqual(code, 1)
        self.assertIn("no vault at", said)
        touch(os.path.join(self.home, "Notes", "n.md"), "note", mtime=1_000_000)
        code, said = self.vault()
        self.assertEqual(code, 1)
        self.assertIn("no readable state from the PC", said)
        mine, now = self.m.build_manifest(self.m.load_conf()), int(time.time())
        self.write_peer(mine, now - 60)
        code, said = self.vault()
        self.assertEqual(code, 0, said)
        self.assertIn("in step with the PC", said)
        mine["vault"]["new.md"] = ["0000", now - 120]
        self.write_peer(mine, now - 60)
        code, said = self.vault()
        self.assertEqual(code, self.m.VAULT_BEHIND)
        self.assertIn("1 notes differ from the PC's", said)

    def test_a_note_moved_here_is_not_behind(self):
        notes = os.path.join(self.home, "Notes")
        for n in ("moved.md", "changed.md", "a/README.md", "stays.md"):
            touch(os.path.join(notes, n), "note " + n, mtime=1_000_000)
        man, now = self.m.build_manifest(self.m.load_conf()), int(time.time())
        man["vault"]["there.md"] = man["vault"].pop("stays.md")     # renamed there: this machine is behind
        self.write_peer(man, now - 60)
        for n in ("moved.md", "changed.md", "a/README.md"):
            os.makedirs(os.path.join(notes, "Archive"), exist_ok=True)
            os.rename(os.path.join(notes, n), os.path.join(notes, "Archive", os.path.basename(n)))
        touch(os.path.join(notes, "Archive", "changed.md"), "new text", mtime=now - 10)
        with mock.patch.object(self.m.os, "stat", side_effect=self.stat_with_old_change_time(
                os.path.join(notes, "stays.md"))):
            code, said = self.vault()
        self.assertEqual(code, self.m.VAULT_BEHIND)
        self.assertIn("1 notes differ from the PC's", said)
        self.assertIn("there.md", said)
        # A changed note with a name others have too is no proof of a move.
        touch(os.path.join(notes, "Archive", "README.md"), "another", mtime=now - 10)
        touch(os.path.join(notes, "b", "README.md"), "a third", mtime=now - 10)
        self.assertIn("a/README.md", self.vault()[1])

    @staticmethod
    def stat_with_old_change_time(path):
        real = os.stat
        def stat(p, *a, **k):
            st = real(p, *a, **k)
            if p != path:
                return st
            return type("S", (), {"st_ctime": 1_000_000, "st_size": st.st_size, "st_mtime": st.st_mtime,
                                  "st_mtime_ns": st.st_mtime_ns})
        return stat

    def test_conflict_copies_are_a_note_not_a_problem(self):
        touch(self.school("a.md"), mtime=1_000_000)
        touch(self.school("a.sync-conflict-20261217-192524-ABCDEFG.md"), mtime=1_000_000)
        c = self.m.load_conf()
        mine = self.m.build_manifest(c)
        self.write_peer(mine, int(time.time()) - 60)
        res = self.m.evaluate(c, mine)
        self.assertTrue(res["ok"], res["line"])
        self.assertIn("1 conflict copies to sort out", res["line"])

    def test_thread_folders_go_one_way_and_only_what_thread_lets_travel(self):
        fl = {f["id"]: f for f in self.m.folder_list(self.m.load_conf())}
        self.assertEqual((fl["threads-lap"]["type"], fl["threads-pc"]["type"]), ("sendonly", "receiveonly"))
        self.assertEqual(fl["threads-pc"]["abs"], os.path.join(self.home, "agentic", "peers", "pc", "threads"))
        self.assertEqual(fl["talks-lap"]["abs"], os.path.join(self.home, ".claude", "projects"))
        self.assertNotIn("threads-hub", fl)
        sid, other = "0b1c2d3e-0000-4000-8000-00000000000a", "0b1c2d3e-0000-4000-8000-00000000000b"
        for s_ in (sid, other):
            touch(os.path.join(self.home, ".claude", "projects", "-work", s_ + ".jsonl"), "{}")
        self.m.TRAVEL = False
        self.m.travel = lambda: {"names": ["demo", "a*b"], "sessions": [sid, "../x"]}
        self.assertEqual(self.m.ignore_patterns(fl["talks-lap"]), [f"!/-work/{sid}.jsonl", f"!/-work/{sid}", "*"])
        self.assertEqual(self.m.ignore_patterns(fl["threads-lap"]), ["!/demo.*", "*"])
        self.assertEqual(self.m.ignore_patterns(fl["talks-pc"]), [])          # the copy here takes what comes
        self.m.TRAVEL = False
        self.m.travel = lambda: None                                          # thread can't say: send nothing
        self.assertEqual(self.m.ignore_patterns(fl["threads-lap"]), ["*"])
        self.assertEqual(self.m.ignore_patterns(fl["talks-lap"]), ["*"])

    def test_no_peer_state_and_no_syncthing(self):
        c = self.m.load_conf()
        self.m.syncthing_state = lambda c: None
        res = self.m.evaluate(c, self.m.build_manifest(c))
        self.assertFalse(res["ok"])
        self.assertIn("Syncthing isn't running here", res["line"])
        self.assertIn("no state from the PC yet", res["line"])

    def test_publish_rewrites_the_manifest_only_when_it_changed(self):
        c = self.m.load_conf()
        man = self.m.build_manifest(c)
        at1 = self.m.publish(c, man)
        p = os.path.join(self.m.SHARED_STATE, "lap.json")
        os.utime(p, (1, 1))
        self.assertEqual(self.m.publish(c, man), at1)
        self.assertEqual(os.stat(p).st_mtime, 1)
        self.assertTrue(os.path.exists(os.path.join(self.m.SHARED_STATE, "lap.seen.json")))

    def test_tick_tells_on_arrival_and_on_change_only(self):
        self.m.SETTLE = 0
        c = self.m.load_conf()
        self.write_peer(self.m.build_manifest(c), int(time.time()))
        self.m.cmd_tick([])
        self.assertEqual(len(self.told), 1)
        self.assertTrue(self.told[0].startswith("Arrived: In step with the PC"))
        self.m.cmd_tick([])
        self.assertEqual(len(self.told), 1)                       # nothing new: quiet
        self.st["folders"]["school"] = {"state": "idle", "error": "folder path missing"}
        self.m.cmd_tick([])
        self.assertEqual(len(self.told), 1)                       # once could be a passing state
        self.m.cmd_tick([])
        self.assertEqual(len(self.told), 2)
        self.assertIn("folder path missing", self.told[1])
        self.st["folders"]["school"] = {"state": "idle"}
        self.m.cmd_tick([])
        self.assertTrue(self.told[-1].startswith("In step"))      # back in step: said once
        self.assertEqual(len(self.told), 3)

    def test_hardened_config_announces_nothing(self):
        if not shutil.which("syncthing"):
            self.skipTest("no syncthing")
        st = os.path.join(self.home, "st")
        subprocess.run(["syncthing", "generate", "--home", st], check=True, capture_output=True)
        self.m.harden_xml(os.path.join(st, "config.xml"), "10.0.0.1")
        x = open(os.path.join(st, "config.xml")).read()
        for want in ("<listenAddress>tcp://10.0.0.1:22000</listenAddress>", "<globalAnnounceEnabled>false",
                     "<localAnnounceEnabled>false", "<relaysEnabled>false", "<natEnabled>false",
                     "<urAccepted>-1", "<crashReportingEnabled>false"):
            self.assertIn(want, x)
        self.assertNotIn("<listenAddress>default", x)


if __name__ == "__main__":
    unittest.main()
