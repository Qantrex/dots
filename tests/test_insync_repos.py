"""insync's git repos through the hub: two throwaway homes (lap and pc) and a hub that is a local folder of bare
repos. Each side's view of the other's manifest is the other's real repo state."""
import os
import shutil
import subprocess
import tempfile
import unittest
from importlib.machinery import SourceFileLoader

BIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", ".local", "bin")
INSYNC = os.path.join(BIN, "insync")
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


if __name__ == "__main__":
    unittest.main()
