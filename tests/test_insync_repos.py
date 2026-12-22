"""insync's git repos through the hub: two throwaway homes (lap and pc) and a hub that is a local folder of bare
repos. Each side's view of the other's manifest is the other's real repo state."""
import base64
import os
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from importlib.machinery import SourceFileLoader

BIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", ".local", "bin")
INSYNC = os.environ.get("INSYNC_UNDER_TEST") or os.path.join(BIN, "insync")
GITENV = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t",
          "GIT_AUTHOR_EMAIL": "t@example.org", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.org"}


def load(root, me):
    home = os.path.join(root, me)
    os.makedirs(home, exist_ok=True)
    os.environ.update({"INSYNC_CONF": os.path.join(root, "conf"), "INSYNC_LOCAL": os.path.join(home, ".local-insync"),
                       "INSYNC_CACHE": os.path.join(home, ".cache-insync"), "INSYNC_ME": me,
                       "INSYNC_ST_HOME": os.path.join(home, "st")})
    import importlib.util
    spec = importlib.util.spec_from_loader(f"insync_{me}", SourceFileLoader(f"insync_{me}", INSYNC))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.HOME = home
    return m


class ReposTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        os.environ.update(GITENV, INSYNC_GIT_LOCAL="1")
        self.conf = {"hub": "hub", "hosts": {"lap": {"label": "laptop"}, "pc": {"label": "PC"}, "hub": {}},
                     "folders": [],
                     "repos": {"hosts": ["lap", "pc"], "roots": [{"path": "Projects", "depth": 1}], "skip": ["Projects/big"],
                               "hub_root": os.path.join(self.root, "hub")}}
        self.lap = load(self.root, "lap")
        self.pc = load(self.root, "pc")
        self.lap.save_conf(self.conf)
        for a, b in ((self.lap, self.pc), (self.pc, self.lap)):
            a.peer_manifest = (lambda other: lambda h: (
                {"repos": {r: i for r in other.repo_list(self.conf) for i in [other.repo_info(r)] if i}}, 0))(b)
        self.repo("lap", "Projects/app")
        self.sync("lap")
        self.clone_to_pc("Projects/app")

    def tearDown(self):
        shutil.rmtree(self.root)

    def g(self, who, rel, *args):
        return subprocess.run(["git", "-C", os.path.join(self.root, who, rel), *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def write(self, who, rel, name, text):
        with open(os.path.join(self.root, who, rel, name), "w") as f:
            f.write(text)

    def commit(self, who, rel, name="a.txt", text="x"):
        self.write(who, rel, name, text)
        self.g(who, rel, "add", name)
        self.g(who, rel, "commit", "-qm", f"{name} {text}")
        return self.g(who, rel, "rev-parse", "HEAD")

    def repo(self, who, rel):
        os.makedirs(os.path.join(self.root, who, rel))
        self.g(who, rel, "init", "-q", "-b", "main")
        self.commit(who, rel, "a.txt", "one")

    def clone_to_pc(self, rel):
        self.pc.cmd_clone([rel])

    def sync(self, who):
        return (self.lap if who == "lap" else self.pc).sync_repos(self.conf)

    def head(self, who, rel, br="main"):
        return self.g(who, rel, "rev-parse", f"refs/heads/{br}")

    def test_clone_brings_the_branches_and_checks_out_the_same_one(self):
        self.assertEqual(self.head("pc", "Projects/app"), self.head("lap", "Projects/app"))
        self.assertEqual(self.g("pc", "Projects/app", "symbolic-ref", "--short", "HEAD"), "main")

    def test_a_clean_checked_out_branch_fast_forwards(self):
        new = self.commit("lap", "Projects/app", "a.txt", "two")
        self.sync("lap")
        res = self.sync("pc")
        self.assertEqual(res["notes"], [])
        self.assertEqual(self.head("pc", "Projects/app"), new)
        with open(os.path.join(self.root, "pc", "Projects/app", "a.txt")) as f:
            self.assertEqual(f.read(), "two")

    def test_a_branch_not_checked_out_moves_by_update_ref(self):
        self.g("lap", "Projects/app", "branch", "side")
        self.sync("lap")
        self.sync("pc")                  # new there: created here, not checked out
        self.g("lap", "Projects/app", "checkout", "-q", "side")
        new = self.commit("lap", "Projects/app", "b.txt", "side")
        self.sync("lap")
        self.assertEqual(self.sync("pc")["notes"], ["Projects/app: the laptop is on branch side, this machine on main"])
        self.assertEqual(self.head("pc", "Projects/app", "side"), new)
        self.assertEqual(self.g("pc", "Projects/app", "symbolic-ref", "--short", "HEAD"), "main")

    def test_a_branch_deleted_here_stays_deleted(self):
        self.g("lap", "Projects/app", "branch", "old")
        self.sync("lap")
        self.sync("pc")
        self.g("pc", "Projects/app", "branch", "-q", "-D", "old")
        self.sync("pc")
        self.assertEqual(self.g("pc", "Projects/app", "branch", "--list", "old"), "")

    def test_the_other_machine_on_another_branch_is_a_note(self):
        self.g("lap", "Projects/app", "checkout", "-q", "-b", "feat")
        self.sync("lap")
        res = self.sync("pc")
        self.assertIn("Projects/app: the laptop is on branch feat, this machine on main", res["notes"])

    def test_uncommitted_changes_here_stop_the_move(self):
        self.commit("lap", "Projects/app", "a.txt", "two")
        self.sync("lap")
        before = self.head("pc", "Projects/app")
        self.write("pc", "Projects/app", "a.txt", "mine")
        res = self.sync("pc")
        self.assertEqual(self.head("pc", "Projects/app"), before)
        self.assertTrue(any("uncommitted changes here" in n for n in res["notes"]), res)
        with open(os.path.join(self.root, "pc", "Projects/app", "a.txt")) as f:
            self.assertEqual(f.read(), "mine")

    def test_new_files_that_already_arrived_only_move_the_branch(self):
        new = self.commit("lap", "Projects/app", "new.txt", "n")
        self.sync("lap")
        self.write("pc", "Projects/app", "new.txt", "n")       # untracked here, as another tool brought it
        self.assertEqual(self.sync("pc")["notes"], [])
        self.assertEqual(self.head("pc", "Projects/app"), new)
        self.assertEqual(self.g("pc", "Projects/app", "status", "--porcelain"), "")

    def test_files_that_arrived_without_their_executable_bit_still_move_the_branch(self):
        self.write("lap", "Projects/app", "run.sh", "echo hi\n")
        os.chmod(os.path.join(self.root, "lap", "Projects/app/run.sh"), 0o755)
        self.g("lap", "Projects/app", "add", "run.sh")
        self.g("lap", "Projects/app", "commit", "-qm", "run")
        new = self.head("lap", "Projects/app")
        self.sync("lap")
        self.write("pc", "Projects/app", "run.sh", "echo hi\n")   # same content, mode 644
        self.assertEqual(self.sync("pc")["notes"], [])
        self.assertEqual(self.head("pc", "Projects/app"), new)
        self.assertEqual(self.g("pc", "Projects/app", "status", "--porcelain"), "")
        self.assertTrue(os.access(os.path.join(self.root, "pc", "Projects/app/run.sh"), os.X_OK))

    def test_untracked_files_in_the_way_are_told(self):
        self.commit("lap", "Projects/app", "new.txt", "theirs")
        self.sync("lap")
        self.write("pc", "Projects/app", "new.txt", "mine")
        res = self.sync("pc")
        self.assertTrue(any("untracked files here are in the way" in n for n in res["notes"]), res)

    def test_a_rebase_in_progress_is_left_alone(self):
        self.commit("lap", "Projects/app", "a.txt", "two")
        self.sync("lap")
        before = self.head("pc", "Projects/app")
        os.makedirs(os.path.join(self.root, "pc", "Projects/app/.git/rebase-merge"))
        res = self.sync("pc")
        self.assertEqual(self.head("pc", "Projects/app"), before)
        self.assertIn("Projects/app: left alone while a rebase is in progress here", res["notes"])

    def test_an_unreachable_hub_is_one_note_and_no_problem(self):
        self.commit("lap", "Projects/app", "a.txt", "two")
        self.lap.hub_reachable = lambda c: False
        res = self.sync("lap")
        self.assertEqual(res["problems"], [])
        self.assertEqual(res["notes"], ["git repos not carried: the hub can't be reached"])
        self.assertEqual(self.lap.read_json(os.path.join(self.lap.LOCAL, "repos-result.json"))["notes"],
                         res["notes"])

    def test_a_machine_not_in_repos_hosts_does_nothing(self):
        self.conf["repos"]["hosts"] = ["pc"]
        new = self.commit("lap", "Projects/app", "a.txt", "two")
        self.assertEqual(self.sync("lap")["notes"], [])
        self.sync("pc")
        self.assertNotEqual(self.head("pc", "Projects/app"), new)

    def test_files_that_already_are_the_newer_commit_only_move_the_branch(self):
        new = self.commit("lap", "Projects/app", "a.txt", "two")
        self.sync("lap")
        self.write("pc", "Projects/app", "a.txt", "two")     # as LiveSync brings files before git
        self.assertEqual(self.sync("pc")["notes"], [])
        self.assertEqual(self.head("pc", "Projects/app"), new)
        self.assertEqual(self.g("pc", "Projects/app", "status", "--porcelain"), "")

    def test_an_edit_in_the_second_the_index_was_written_is_seen(self):
        """git's racy case made certain: same size, inode and time as the index has it (ctime is not looked at)."""
        new = self.commit("lap", "Projects/app", "a.txt", "two")
        self.sync("lap")
        self.g("pc", "Projects/app", "config", "core.trustctime", "false")
        self.g("pc", "Projects/app", "config", "core.checkStat", "minimal")
        repo = os.path.join(self.root, "pc", "Projects/app")
        path = os.path.join(repo, "a.txt")
        os.utime(path, (1_700_000_000, 1_700_000_000))       # older than the index, or git marks it for a check itself
        self.g("pc", "Projects/app", "update-index", "--refresh")
        was = os.stat(path)
        with open(path) as f:
            old = f.read()
        self.write("pc", "Projects/app", "a.txt", "two")
        self.assertEqual(len(old), was.st_size)
        self.assertEqual(os.stat(path).st_size, was.st_size)
        for p in (path, os.path.join(repo, ".git", "index")):
            os.utime(p, ns=(was.st_mtime_ns, was.st_mtime_ns))
        self.assertEqual(self.pc.index_tree("Projects/app"), self.g("lap", "Projects/app", "rev-parse", new + "^{tree}"))

    def test_branches_that_went_different_ways_are_told_not_touched(self):
        self.commit("lap", "Projects/app", "a.txt", "lap")
        self.sync("lap")
        mine = self.commit("pc", "Projects/app", "b.txt", "pc")
        res = self.sync("pc")
        self.assertEqual(self.head("pc", "Projects/app"), mine)
        self.assertTrue(any("different ways" in n for n in res["notes"]), res)

    def test_the_machine_that_is_ahead_is_left_alone(self):
        mine = self.commit("pc", "Projects/app", "a.txt", "pc")
        self.assertEqual(self.sync("pc")["notes"], [])
        self.assertEqual(self.head("pc", "Projects/app"), mine)
        self.sync("lap")
        self.assertEqual(self.head("lap", "Projects/app"), mine)

    def test_origin_and_upstreams_stay_untouched(self):
        self.g("lap", "Projects/app", "remote", "add", "origin", "git@example.org:me/app.git")
        self.commit("lap", "Projects/app", "a.txt", "two")
        self.sync("lap")
        self.assertEqual(self.g("lap", "Projects/app", "remote", "get-url", "origin"), "git@example.org:me/app.git")
        self.assertEqual(self.g("lap", "Projects/app", "remote"), "origin")

    def test_an_origin_that_is_the_other_machine_reads_from_the_hub(self):
        self.g("pc", "Projects/app", "remote", "add", "origin", "lap:Projects/app")
        self.g("pc", "Projects/app", "config", "branch.main.remote", "origin")
        self.g("pc", "Projects/app", "config", "branch.main.merge", "refs/heads/main")
        res = self.sync("pc")
        self.assertTrue(any("origin pointed at the laptop" in n for n in res["tell"]), res)
        new = self.commit("lap", "Projects/app", "a.txt", "three")
        self.sync("lap")
        self.g("pc", "Projects/app", "pull", "-q", "--ff-only")
        self.assertEqual(self.head("pc", "Projects/app"), new)

    def test_pushes_only_when_the_branches_changed(self):
        calls = []
        real = self.lap.git
        self.lap.git = lambda repo, *a, **k: (calls.append(a[0]), real(repo, *a, **k))[1]
        self.sync("lap")
        self.assertNotIn("push", calls)
        self.commit("lap", "Projects/app", "a.txt", "two")
        self.sync("lap")
        self.assertIn("push", calls)

    def test_after_a_move_settings_are_compared_never_copied(self):
        self.conf["repos"]["settings"] = {"Projects/app": {"s.json": ".live.json"}}
        self.conf["repos"]["settings_ignore"] = ["model"]
        self.write("pc", "", ".live.json", '{"a": 2, "model": "x"}')
        self.commit("lap", "Projects/app", "s.json", '{"a": 1, "model": "y"}')
        self.sync("lap")
        res = self.sync("pc")
        self.assertIn("Projects/app: s.json differs from ~/.live.json in a (not copied: take what fits by hand)",
                      res["notes"])
        with open(os.path.join(self.root, "pc", ".live.json")) as f:
            self.assertEqual(f.read(), '{"a": 2, "model": "x"}')

    def test_which_repos_are_carried(self):
        for rel in ("Projects/big", "Projects/app/vendor/lib", "Projects/plain/sub"):
            os.makedirs(os.path.join(self.root, "lap", rel, ".git"))
        os.makedirs(os.path.join(self.root, "lap", "Projects/wt"))
        with open(os.path.join(self.root, "lap", "Projects/wt/.git"), "w") as f:
            f.write("gitdir: elsewhere\n")
        self.assertEqual(self.lap.repo_list(self.conf), ["Projects/app"])
        # A work folder leaves its repos to git, at any depth, with spaces in the path
        os.makedirs(os.path.join(self.root, "lap", "School/A B/hw [1]/.git"))
        conf = dict(self.conf, folders=[{"id": "school", "path": "School"}])
        self.assertEqual(self.lap.repo_list(conf), ["Projects/app", "School/A B/hw [1]"])

    def test_repos_only_on_the_other_machine_are_listed_for_clone(self):
        self.repo("lap", "Projects/new")
        self.sync("lap")
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.pc.cmd_repos([])
        self.assertIn("Only on the laptop", buf.getvalue())
        self.assertIn("1 repos only on the laptop (insync repos)", self.sync("pc")["notes"])
        self.assertIn("Projects/new", buf.getvalue())


class SnapshotTest(unittest.TestCase):
    """Uncommitted work: a snapshot on the hub, taken only where nothing is in the way."""
    A = "Projects/app"

    def setUp(self):
        ReposTest.setUp(self)
        self.conf["repos"]["snapshots"] = "on"
        self.keep = []
        for m in (self.lap, self.pc):
            m.travel_keep = lambda: [os.path.join(self.root, k) for k in self.keep]
        self.write("lap", self.A, "run.sh", "#!/bin/sh\n")
        self.write("lap", self.A, "gone.txt", "bye\n")
        self.g("lap", self.A, "add", "-A")
        self.g("lap", self.A, "commit", "-qm", "more")
        self.sync("lap")
        self.sync("pc")

    def read(self, who, name):
        with open(os.path.join(self.root, who, self.A, name), "rb") as f:
            return f.read()

    def state(self, who):
        """HEAD, the index's tree and the work tree's tree: unchanged on every path that refuses."""
        m = self.lap if who == "lap" else self.pc
        return (self.g(who, self.A, "rev-parse", "HEAD"), self.g(who, self.A, "write-tree"), m.index_tree(self.A))

    def edit_lap(self):
        self.write("lap", self.A, "a.txt", "changed\n")
        self.write("lap", self.A, "new file.md", "new\n")
        with open(os.path.join(self.root, "lap", self.A, "bin.dat"), "wb") as f:
            f.write(bytes(range(256)) * 20)
        os.chmod(os.path.join(self.root, "lap", self.A, "run.sh"), 0o755)
        os.remove(os.path.join(self.root, "lap", self.A, "gone.txt"))
        return self.sync("lap")

    def test_uncommitted_work_comes_over_into_a_clean_copy(self):
        self.edit_lap()
        head = self.g("pc", self.A, "rev-parse", "HEAD")
        res = self.sync("pc")
        self.assertEqual(self.read("pc", "a.txt"), b"changed\n")
        self.assertEqual(self.read("pc", "new file.md"), b"new\n")
        self.assertEqual(self.read("pc", "bin.dat"), bytes(range(256)) * 20)
        self.assertTrue(os.access(os.path.join(self.root, "pc", self.A, "run.sh"), os.X_OK))
        self.assertFalse(os.path.exists(os.path.join(self.root, "pc", self.A, "gone.txt")))
        self.assertEqual(self.g("pc", self.A, "rev-parse", "HEAD"), head)
        self.assertEqual(self.g("pc", self.A, "diff", "--cached", "--name-only"), "")      # nothing staged
        self.assertIn('?? "new file.md"', self.g("pc", self.A, "status", "--porcelain"))
        self.assertEqual(self.pc.index_tree(self.A), self.lap.index_tree(self.A))
        self.assertTrue(any("uncommitted changes from the laptop are here now" in t for t in res["tell"]), res)
        self.assertEqual(self.g("lap", self.A, "branch", "--list"), "* main")             # no branch for it

    def test_a_snapshot_is_taken_once_and_a_discard_here_stays(self):
        self.edit_lap()
        self.sync("pc")
        self.g("pc", self.A, "checkout", "-q", "--", ".")
        self.g("pc", self.A, "clean", "-qfd")
        res = self.sync("pc")
        self.assertEqual(self.read("pc", "a.txt"), b"one")
        self.assertEqual(res["tell"], [])

    def test_work_goes_back_and_forth(self):
        self.edit_lap()
        self.sync("pc")
        self.write("pc", self.A, "a.txt", "from the pc\n")
        self.sync("pc")
        self.sync("lap")
        self.assertEqual(self.read("lap", "a.txt"), b"from the pc\n")
        self.write("lap", self.A, "b.txt", "lap again\n")
        self.sync("lap")
        self.sync("pc")
        self.assertEqual(self.read("pc", "b.txt"), b"lap again\n")
        self.assertEqual(self.read("pc", "a.txt"), b"from the pc\n")
        self.assertEqual(self.pc.index_tree(self.A), self.lap.index_tree(self.A))
        # Quiet once both have the same files: no further tells either way.
        self.assertEqual(self.sync("lap")["tell"] + self.sync("pc")["tell"] + self.sync("lap")["tell"], [])

    def test_snapshots_missed_here_still_come(self):
        self.edit_lap()
        self.sync("pc")
        self.write("lap", self.A, "a.txt", "second\n")
        self.sync("lap")
        self.write("lap", self.A, "a.txt", "third\n")
        self.sync("lap")
        res = self.sync("pc")
        self.assertEqual(self.read("pc", "a.txt"), b"third\n", res)
        self.assertEqual(self.pc.index_tree(self.A), self.lap.index_tree(self.A))

    def test_on_the_way_back_missed_snapshots_still_come(self):
        self.edit_lap()
        self.sync("pc")
        self.write("pc", self.A, "a.txt", "pc once\n")
        self.sync("pc")
        self.sync("lap")
        self.write("lap", self.A, "a.txt", "lap once\n")
        self.sync("lap")
        self.write("lap", self.A, "a.txt", "lap twice\n")
        self.sync("lap")
        res = self.sync("pc")
        self.assertEqual(self.read("pc", "a.txt"), b"lap twice\n", res)

    def test_changes_on_both_are_told_and_nothing_is_touched(self):
        self.edit_lap()
        self.write("pc", self.A, "a.txt", "pc's own\n")
        before = self.state("pc")
        res = self.sync("pc")
        self.assertEqual(self.state("pc"), before)
        self.assertIn("Projects/app: uncommitted work on the laptop not brought: this copy has uncommitted changes "
                      "of its own", res["notes"])

    def test_after_the_taken_work_is_committed_there_this_copy_moves_clean(self):
        self.edit_lap()
        self.sync("pc")
        self.g("lap", self.A, "add", "-A")
        self.g("lap", self.A, "commit", "-qm", "all of it")
        self.sync("lap")
        res = self.sync("pc")
        self.assertEqual(self.head("pc", self.A), self.head("lap", self.A))
        self.assertEqual(self.g("pc", self.A, "status", "--porcelain"), "")
        self.assertEqual(res["notes"], [])

    def test_after_part_is_committed_there_the_branch_moves_and_the_rest_stays(self):
        self.edit_lap()
        self.sync("pc")
        self.g("lap", self.A, "add", "a.txt")
        self.g("lap", self.A, "commit", "-qm", "part")
        self.sync("lap")
        res = self.sync("pc")
        self.assertEqual(self.head("pc", self.A), self.head("lap", self.A))
        self.assertEqual(self.pc.index_tree(self.A), self.lap.index_tree(self.A))
        self.assertNotIn("a.txt", self.g("pc", self.A, "status", "--porcelain"))
        self.assertEqual(res["notes"], [], res)

    def test_a_commit_and_new_work_there_arrive_in_one_tick(self):
        self.commit("lap", self.A, "c.txt", "committed")
        self.write("lap", self.A, "c.txt", "and changed\n")
        self.sync("lap")
        self.sync("pc")
        self.assertEqual(self.head("pc", self.A), self.head("lap", self.A))
        self.assertEqual(self.read("pc", "c.txt"), b"and changed\n")

    def test_dropped_there_is_told_once_and_kept_here(self):
        self.edit_lap()
        self.sync("pc")
        self.g("lap", self.A, "checkout", "-q", "--", ".")
        self.g("lap", self.A, "clean", "-qfd")
        self.sync("lap")
        res = self.sync("pc")
        self.assertEqual(res["tell"], ["Projects/app: the laptop dropped the uncommitted changes it had; the copy "
                                       "here keeps them"])
        self.assertEqual(self.read("pc", "a.txt"), b"changed\n")
        self.assertEqual(self.sync("pc")["tell"], [])

    def assert_withheld(self, why):
        before = self.state("pc")
        res = self.sync("pc")
        self.assertEqual(self.state("pc"), before)
        self.assertIn(f"Projects/app: uncommitted work on the laptop not brought: {why}", res["notes"])
        hub = os.path.join(self.root, "hub", self.lap.repo_slug(self.A) + ".git")
        refs = subprocess.run(["git", "-C", hub, "for-each-ref", "refs/hosts/lap/snapshot"], capture_output=True,
                              text=True).stdout
        self.assertEqual(refs, "")

    def test_a_secret_stays_home(self):
        self.write("lap", self.A, "conf.ini", "[db]\npassword = hunter2hunter2\n")
        self.sync("lap")
        self.assert_withheld("a changed file looks like it holds a secret (conf.ini)")

    def test_a_secret_name_stays_home(self):
        self.write("lap", self.A, "recovery-codes.txt", "1234\n")
        self.sync("lap")
        self.assert_withheld("a new file's name looks secret (recovery-codes.txt)")

    def test_a_big_untracked_file_keeps_it_home(self):
        with open(os.path.join(self.root, "lap", self.A, "big.iso"), "wb") as f:
            f.truncate(51 << 20)
        self.sync("lap")
        self.assert_withheld("an untracked file is over 50 MB (big.iso)")

    def test_lfs_files_stay_home(self):
        self.write("lap", self.A, ".gitattributes", "*.psd filter=lfs diff=lfs merge=lfs -text\n")
        self.g("lap", self.A, "add", ".gitattributes")
        self.g("lap", self.A, "commit", "-qm", "lfs")
        self.sync("lap")
        self.sync("pc")
        self.write("lap", self.A, "art.psd", "layers")
        self.sync("lap")
        self.assert_withheld("Git LFS or filtered files changed (art.psd)")

    def test_a_rebase_there_keeps_it_home(self):
        self.write("lap", self.A, "a.txt", "mid-rebase\n")
        os.makedirs(os.path.join(self.root, "lap", self.A, ".git", "rebase-merge"))
        self.sync("lap")
        self.assert_withheld("a rebase is in progress there")

    def test_a_security_thread_folder_is_kept_and_quiet(self):
        self.keep = ["lap/Projects"]
        self.edit_lap()
        before = self.state("pc")
        res = self.sync("pc")
        self.assertEqual(self.state("pc"), before)
        self.assertEqual(res["notes"], [])
        self.assertFalse(os.path.exists(os.path.join(self.root, "hub", self.lap.repo_slug(self.A) + ".git", "refs",
                                                     "hosts", "lap", "snapshot")))

    def test_report_mode_changes_nothing(self):
        self.conf["repos"]["snapshots"] = "report"
        self.edit_lap()
        before = self.state("pc")
        res = self.sync("pc")
        self.assertEqual(self.state("pc"), before)
        self.assertIn("Projects/app: 5 uncommitted changes on the laptop would come here (snapshots: report)",
                      res["notes"])

    def test_a_repo_that_runs_live_is_never_written(self):
        self.conf["repos"]["relink"] = [self.A]
        self.edit_lap()
        before = self.state("pc")
        res = self.sync("pc")
        self.assertEqual(self.state("pc"), before)
        self.assertTrue(any("its files run live here" in n for n in res["notes"]), res)

    def test_an_ignored_file_in_the_way_stops_it_whole(self):
        self.write("lap", self.A, ".gitignore", "*.log\n")
        self.g("lap", self.A, "add", ".gitignore")
        self.g("lap", self.A, "commit", "-qm", "ignore")
        self.sync("lap")
        self.sync("pc")
        self.write("pc", self.A, "run.log", "pc log\n")
        self.g("lap", self.A, "rm", "-q", "--cached", ".gitignore")
        os.remove(os.path.join(self.root, "lap", self.A, ".gitignore"))
        self.write("lap", self.A, "run.log", "lap log\n")
        self.write("lap", self.A, "a.txt", "two\n")
        self.sync("lap")
        before = self.state("pc")
        res = self.sync("pc")
        self.assertEqual(self.read("pc", "run.log"), b"pc log\n")
        self.assertEqual(self.read("pc", "a.txt"), b"one")
        self.assertEqual(self.state("pc")[:2], before[:2])
        self.assertTrue(any("git apply refused" in n for n in res["notes"]), res)


for _n in ("tearDown", "g", "write", "commit", "repo", "clone_to_pc", "sync", "head"):
    setattr(SnapshotTest, _n, getattr(ReposTest, _n))


class PrivateTest(unittest.TestCase):
    """The private configs: only the listed files, through their own repo, written mode 600, never over a change."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        os.environ.update(GITENV, INSYNC_GIT_LOCAL="1")
        self.conf = {"hub": "hub", "hosts": {"lap": {"label": "laptop"}, "pc": {"label": "PC"}, "hub": {}},
                     "folders": [],
                     "repos": {"hosts": ["lap", "pc"], "roots": [], "hub_root": os.path.join(self.root, "hub"),
                               "private": [".config/mail/accounts.conf", ".config/tool/list"]}}
        self.lap = load(self.root, "lap")
        self.pc = load(self.root, "pc")
        self.lap.save_conf(self.conf)
        for a, b in ((self.lap, self.pc), (self.pc, self.lap)):
            a.peer_manifest = (lambda other: lambda h: ({"private": other.private_head()}, 0))(b)

    def tearDown(self):
        shutil.rmtree(self.root)

    def put(self, who, rel, text):
        p = os.path.join(self.root, who, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def get(self, who, rel):
        with open(os.path.join(self.root, who, rel)) as f:
            return f.read()

    def sync(self, who):
        return (self.lap if who == "lap" else self.pc).sync_repos(self.conf)

    def test_a_change_travels_and_lands_private(self):
        self.put("lap", ".config/mail/accounts.conf", "source = imaps://me@host\n")
        self.put("lap", ".config/other", "not listed")
        self.sync("lap")
        res = self.sync("pc")
        self.assertEqual(self.get("pc", ".config/mail/accounts.conf"), "source = imaps://me@host\n")
        self.assertEqual(os.stat(os.path.join(self.root, "pc", ".config/mail/accounts.conf")).st_mode & 0o777, 0o600)
        self.assertFalse(os.path.exists(os.path.join(self.root, "pc", ".config/other")))
        self.assertTrue(any("taken from the other machine" in n for n in res["notes"]), res)
        self.put("pc", ".config/mail/accounts.conf", "source = imaps://me@host2\n")
        self.sync("pc")
        self.sync("lap")
        self.assertEqual(self.get("lap", ".config/mail/accounts.conf"), "source = imaps://me@host2\n")

    def test_different_files_changed_on_both_machines_merge(self):
        self.put("lap", ".config/mail/accounts.conf", "a\n")
        self.sync("lap")
        self.sync("pc")
        self.put("lap", ".config/mail/accounts.conf", "a2\n")
        self.put("pc", ".config/tool/list", "b\n")
        self.sync("lap")
        self.sync("pc")
        self.sync("lap")
        for who in ("lap", "pc"):
            self.assertEqual(self.get(who, ".config/mail/accounts.conf"), "a2\n")
            self.assertEqual(self.get(who, ".config/tool/list"), "b\n")

    def test_the_same_file_changed_on_both_is_told_and_untouched(self):
        self.put("lap", ".config/tool/list", "one\n")
        self.sync("lap")
        self.sync("pc")
        self.put("lap", ".config/tool/list", "lap\n")
        self.put("pc", ".config/tool/list", "pc\n")
        self.sync("lap")
        res = self.sync("pc")
        self.assertEqual(self.get("pc", ".config/tool/list"), "pc\n")
        self.assertTrue(any("differ here and on the" in n for n in res["notes"]), res)

    def test_a_file_with_a_password_in_it_stays_here(self):
        self.put("lap", ".config/mail/accounts.conf", "source = imaps://me:hunter2@host\n")
        res = self.sync("lap")
        self.assertTrue(any("holds a password itself" in p for p in res["problems"]), res)
        self.sync("pc")
        self.assertFalse(os.path.exists(os.path.join(self.root, "pc", ".config/mail/accounts.conf")))

    def test_the_first_join_takes_what_it_can_and_names_the_rest(self):
        # Both machines had the files before they knew of each other: one equal, one different, one only there.
        for who in ("lap", "pc"):
            self.put(who, ".config/tool/list", "same\n")
        self.put("lap", ".config/mail/accounts.conf", "lap\n")
        self.put("pc", ".config/mail/accounts.conf", "pc\n")
        self.conf["repos"]["private"].append(".config/only/there")
        self.put("lap", ".config/only/there", "new\n")
        self.sync("lap")
        res = self.sync("pc")
        self.assertEqual(self.get("pc", ".config/only/there"), "new\n")
        self.assertEqual(self.get("pc", ".config/mail/accounts.conf"), "pc\n")
        self.assertEqual([n for n in res["notes"] if "differ here" in n],
                         ["private configs differ here and on the laptop: ~/.config/mail/accounts.conf "
                          "(insync private take <file> on the machine whose version should go)"])
        # Nothing is settled by who ticks next: the laptop keeps its version and is told too.
        self.sync("pc")
        res = self.sync("lap")
        self.assertEqual(self.get("lap", ".config/mail/accounts.conf"), "lap\n")
        self.assertTrue(any("differ here" in n for n in res["notes"]), res)
        # The way out: the PC takes the laptop's version, and then everything is in step both ways.
        self.pc.cmd_private(["take", os.path.join(self.root, "pc", ".config/mail/accounts.conf")])
        self.assertEqual(self.get("pc", ".config/mail/accounts.conf"), "lap\n")
        self.assertEqual(self.sync("pc")["notes"], [])
        self.assertEqual(self.sync("lap")["notes"], [])
        self.put("pc", ".config/mail/accounts.conf", "later\n")
        self.sync("pc")
        self.sync("lap")
        self.assertEqual(self.get("lap", ".config/mail/accounts.conf"), "later\n")

    def test_works_from_a_folder_inside_home(self):
        # The timer and hand runs start anywhere; inside ~, git reads paths from the current folder.
        sub = os.path.join(self.root, "lap", "Projects", "x")
        os.makedirs(sub)
        self.put("lap", ".config/tool/list", "x\n")
        old = os.getcwd()
        os.chdir(sub)
        try:
            res = self.sync("lap")
        finally:
            os.chdir(old)
        self.assertEqual(res["problems"], [])
        self.assertTrue(self.lap.private_head())

    def test_a_deletion_deletes_nothing_elsewhere(self):
        self.put("lap", ".config/tool/list", "x\n")
        self.sync("lap")
        self.sync("pc")
        os.remove(os.path.join(self.root, "lap", ".config/tool/list"))
        self.sync("lap")
        self.sync("pc")
        self.assertEqual(self.get("pc", ".config/tool/list"), "x\n")


class FakeImap(threading.Thread):
    """A TLS IMAP server on localhost that knows one password; `answer` overrides what a login gets."""

    def __init__(self, d, password):
        super().__init__(daemon=True)
        self.cert, key = os.path.join(d, "cert.pem"), os.path.join(d, "key.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                        "-nodes", "-keyout", key, "-out", self.cert, "-days", "2", "-subj", "/CN=localhost",
                        "-addext", "subjectAltName=DNS:localhost"], check=True, capture_output=True)
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ctx.load_cert_chain(self.cert, key)
        self.password, self.answer, self.commands = password, None, []
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.where = f"localhost:{self.sock.getsockname()[1]}"
        self.start()

    def run(self):
        while True:
            try:
                raw, _ = self.sock.accept()
            except OSError:
                return
            try:
                with self.ctx.wrap_socket(raw, server_side=True) as s, s.makefile("rwb", buffering=0) as f:
                    self.talk(f)
            except OSError:
                pass

    def talk(self, f):
        f.write(b"* OK ready\r\n")
        for line in f:
            tag, cmd = line.split()[:2]
            self.commands.append(cmd.decode())
            if cmd == b"CAPABILITY":
                f.write(b"* CAPABILITY IMAP4rev1 AUTH=PLAIN\r\n" + tag + b" OK done\r\n")
            elif cmd == b"AUTHENTICATE":
                f.write(b"+ \r\n")
                _, user, pw = base64.b64decode(f.readline()).split(b"\0")
                good = user == b"me@example.org" and pw == self.password
                f.write(tag + (self.answer or (b" OK in" if good else b" NO [AUTHENTICATIONFAILED] wrong")) + b"\r\n")
            elif cmd == b"LOGOUT":
                f.write(b"* BYE\r\n" + tag + b" OK bye\r\n")
                return


class MailKeysTest(unittest.TestCase):
    """insync mailkeys with stand-ins for rbw and secret-tool: values only through pipes, only changes stored."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.bin = os.path.join(self.root, "bin")
        os.makedirs(self.bin)
        self.store = os.path.join(self.root, "keyring")
        os.makedirs(self.store)
        with open(os.path.join(self.bin, "rbw"), "w") as f:
            f.write('#!/bin/sh\n[ "$1" = unlocked ] && exit "${RBW_LOCKED:-0}"\n'
                    '[ "$1" = get ] && [ -f "$VAULT/$2" ] && { cat "$VAULT/$2"; echo; exit 0; }\nexit 1\n')
        with open(os.path.join(self.bin, "secret-tool"), "w") as f:
            f.write('#!/bin/sh\nset -- "$@"\ncase $1 in\n'
                    'lookup) [ -f "$KEYRING/$5" ] && cat "$KEYRING/$5";;\n'
                    'store) cat > "$KEYRING/$6"; echo x >> "$KEYRING/stores";;\nesac\n')
        for n in ("rbw", "secret-tool"):
            os.chmod(os.path.join(self.bin, n), 0o755)
        self.vault = os.path.join(self.root, "vault")
        os.makedirs(self.vault)
        with open(os.path.join(self.vault, "Mail item"), "w") as f:
            f.write("abcd efgh")
        os.environ.update(PATH=self.bin + os.pathsep + os.environ["PATH"], VAULT=self.vault, KEYRING=self.store,
                          RBW_LOCKED="0")
        self.imap = FakeImap(self.root, b"abcdefgh")
        self.addCleanup(self.imap.sock.close)
        os.environ["SSL_CERT_FILE"] = self.imap.cert
        self.addCleanup(os.environ.pop, "SSL_CERT_FILE", None)
        self.m = load(self.root, "lap")
        self.conf({"imap": self.imap.where, "user": "me@example.org"})

    def conf(self, login):
        self.m.save_conf({"hub": "hub", "hosts": {"lap": {}, "hub": {}}, "folders": [],
                          "mail_keys": [{"account": "work", "rbw": "Mail item", "strip": " ", **login}]})

    def keyring(self, value=None):
        p = os.path.join(self.store, "work")
        if value is not None:
            with open(p, "w") as f:
                f.write(value)
        if os.path.exists(p):
            with open(p) as f:
                return f.read()

    def kept(self, out, why):
        """The keyring still holds the old value, nobody is told of a change, and no value was printed."""
        self.assertIn(why, out)
        self.assertNotIn("abcd", out)
        self.assertEqual(self.keyring(), "the old one")
        self.assertFalse(os.path.exists(os.path.join(self.store, "stores")))
        self.assertNotIn("changed", self.m.mailkey_state().get("work", {}))

    def tearDown(self):
        os.environ["PATH"] = os.environ["PATH"].split(os.pathsep, 1)[1]
        shutil.rmtree(self.root)

    def run_keys(self, *args):
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.m.cmd_mailkeys(list(args))
        return buf.getvalue()

    def test_fills_the_keyring_once_and_prints_no_value(self):
        out = self.run_keys()
        self.assertEqual(out, "work: keyring updated\n")
        with open(os.path.join(self.store, "work")) as f:
            self.assertEqual(f.read(), "abcdefgh")
        self.assertEqual(self.run_keys(), "work: keyring already current\n")
        with open(os.path.join(self.store, "stores")) as f:
            self.assertEqual(len(f.readlines()), 1)
        st = self.m.mailkey_state()["work"]
        self.assertIn("changed", st)
        self.assertNotIn("abcd", json_dump(st))

    def test_the_other_machine_learns_only_when(self):
        self.run_keys()
        self.m.syncthing_state = lambda c: None
        c = self.m.load_conf()
        man = self.m.build_manifest(c)
        self.assertEqual(list(man["mailkeys"]), ["work"])
        self.assertIsInstance(man["mailkeys"]["work"], int)
        self.assertNotIn("abcd", json_dump(man))

    def test_a_later_change_there_is_told_here(self):
        self.run_keys()
        checked = self.m.mailkey_state()["work"]["checked"]
        c = self.m.load_conf()
        c["hosts"]["pc"] = {}
        self.m.syncthing_state = lambda c: {"folders": {}, "connected": {"hub": True}}
        for t, told in ((checked - 60, False), (checked + 60, True)):
            self.m.peer_manifest = lambda h, t=t: ({"mailkeys": {"work": t}}, time.time())
            notes = [n for n in self.m.evaluate(c, {"folders": {}})["notes"] if "mail password" in n]
            self.assertEqual(bool(notes), told, notes)

    def test_a_password_that_logs_in_replaces_the_old_one(self):
        self.keyring("the old one")
        self.assertIn("keyring differs from Vaultwarden, whose password logs in", self.run_keys("--check"))
        self.assertEqual(self.keyring(), "the old one")
        self.assertEqual(self.run_keys(), "work: keyring updated\n")
        self.assertEqual(self.keyring(), "abcdefgh")
        self.assertEqual(set(self.imap.commands), {"CAPABILITY", "AUTHENTICATE", "LOGOUT"})

    def test_an_outdated_vault_entry_never_replaces_a_working_one(self):
        self.keyring("the old one")
        self.imap.password = b"the old one"
        self.kept(self.run_keys("--check"), "is refused by the mail server")
        self.kept(self.run_keys(), "refused Vaultwarden's password, keyring left alone")

    def test_an_untested_password_replaces_nothing(self):
        self.keyring("the old one")
        self.imap.answer = b" NO [UNAVAILABLE] later"
        self.kept(self.run_keys(), "couldn't test")
        self.imap.answer = b" BAD what"
        self.kept(self.run_keys(), "couldn't test")
        self.imap.answer = None
        os.environ["SSL_CERT_FILE"] = os.devnull      # a certificate nobody vouches for: no password goes out
        n = self.imap.commands.count("AUTHENTICATE")
        self.kept(self.run_keys(), "couldn't test")
        self.assertEqual(self.imap.commands.count("AUTHENTICATE"), n)
        self.imap.sock.close()
        self.conf({"imap": "localhost:1", "user": "me@example.org"})
        self.kept(self.run_keys(), "couldn't test")
        self.conf({})
        self.kept(self.run_keys(), "mail_keys needs imap and user")

    def test_an_empty_keyring_gets_only_what_logs_in(self):
        self.imap.password = b"another"
        self.assertIn("nothing stored", self.run_keys())
        self.assertIsNone(self.keyring())

    def test_an_account_taken_out_of_the_config_is_not_told(self):
        self.run_keys()
        self.m.syncthing_state = lambda c: {"folders": {}, "connected": {"hub": True}}
        c = self.m.load_conf()
        c["hosts"]["pc"] = {}
        c["mail_keys"] = []
        self.assertEqual(self.m.build_manifest(c)["mailkeys"], {})
        self.m.peer_manifest = lambda h: ({"mailkeys": {"work": int(time.time()) + 60}}, time.time())
        self.assertEqual([n for n in self.m.evaluate(c, {"folders": {}})["notes"] if "mail password" in n], [])

    def test_a_locked_rbw_stops_before_anything(self):
        os.environ["RBW_LOCKED"] = "1"
        with self.assertRaises(SystemExit):
            self.run_keys()
        self.assertFalse(os.path.exists(os.path.join(self.store, "work")))


def json_dump(x):
    import json
    return json.dumps(x)


if __name__ == "__main__":
    unittest.main()
