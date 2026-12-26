#!/usr/bin/env python3
"""Tests for bin/.local/bin/lead: the project file, status, the team-ready rules, check, land, sign-off and the
push gate.

Run: python3 tests/test_lead.py

Everything runs in a throwaway HOME and XDG folders with temp git repos and a bare repo as the remote; pushes
are `git push --dry-run`, which runs the pre-push hook. `thread` is a stand-in script on PATH.
"""
import fcntl
import json
import re
from datetime import datetime
import os
import shutil
import subprocess
import tempfile
import time
import unittest

LEAD = os.environ.get("LEAD_BIN") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", ".local",
                                                  "bin", "lead")
LEAD = os.path.abspath(LEAD)


class Env:
    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="lead-test-")
        self.bin = os.path.join(self.dir, "bin")
        os.makedirs(self.bin)
        os.symlink(LEAD, os.path.join(self.bin, "lead"))
        self.threads = []
        self.write_thread_stub()
        gitconfig = os.path.join(self.dir, "gitconfig")
        with open(gitconfig, "w") as f:
            f.write("[user]\n\tname = Test\n\temail = test@example.org\n[init]\n\tdefaultBranch = main\n"
                    "[advice]\n\tdetachedHead = false\n")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTIC_", "CLAUDE", "GIT_"))}
        self.env.update(HOME=self.dir, XDG_DATA_HOME=os.path.join(self.dir, "data"),
                        XDG_STATE_HOME=os.path.join(self.dir, "state"), GIT_CONFIG_GLOBAL=gitconfig,
                        GIT_CONFIG_NOSYSTEM="1", PATH=self.bin + ":/usr/bin:/bin")
        self.remote = os.path.join(self.dir, "remote.git")
        self.repo = os.path.join(self.dir, "repo")
        self.git(["init", "-q", "--bare", self.remote], cwd=self.dir)
        self.git(["clone", "-q", self.remote, self.repo], cwd=self.dir)
        self.commit("main", {"README.md": "demo\n", "src/app.txt": "app\n"}, "FEAT: start", checkout=False)
        self.git(["push", "-q", "origin", "main"])
        self.git(["branch", "integration", "origin/main"])
        self.run("init", "demo", self.repo)
        self.file = os.path.join(self.dir, "data", "agentic", "projects", "demo", "project.md")

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def write_thread_stub(self):
        with open(os.path.join(self.bin, "thread"), "w") as f:
            f.write("#!/bin/sh\n[ \"$1 $2\" = 'list --json' ] && cat \"$(dirname \"$0\")/threads.json\" && exit 0\n"
                    "[ \"$1 $2\" = 'budget --line' ] && { echo \"$*\" > \"$(dirname \"$0\")/budget-args\"; cat \"$(dirname \"$0\")/budget-line\" 2>/dev/null; exit 0; }\n"
                    "echo \"thread $*\" >> \"$(dirname \"$0\")/thread.log\"\n")
        os.chmod(os.path.join(self.bin, "thread"), 0o755)
        with open(os.path.join(self.bin, "threads.json"), "w") as f:
            json.dump(self.threads, f)

    def git(self, args, cwd=None, check=True, env=None):
        r = subprocess.run(["git"] + args, cwd=cwd or self.repo, capture_output=True, text=True,
                           env=env or self.env)
        if check and r.returncode:
            raise AssertionError(f"git {args}: {r.stderr}")
        return r.stdout.strip()

    def run(self, *args, cwd=None, env=None, stdin=None):
        e = dict(self.env, **(env or {}))
        return subprocess.run([LEAD] + list(args), cwd=cwd or self.repo, capture_output=True, text=True, env=e,
                              input=stdin)

    def commit(self, branch, files, msg="FEAT: work", start="integration", checkout=True, email=None):
        """Commit files ({path: text or None to delete}) on branch (created from start), back on main after."""
        if checkout:
            exists = self.git(["rev-parse", "--verify", "-q", "refs/heads/" + branch], check=False)
            self.git(["checkout", "-q", branch] if exists else ["checkout", "-q", "-b", branch, start])
        for path, text in files.items():
            full = os.path.join(self.repo, path)
            if text is None:
                self.git(["rm", "-q", path])
                continue
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w") as f:
                f.write(text)
            self.git(["add", path])
        args = ["commit", "-q", "-m", msg]
        env = dict(self.env, GIT_AUTHOR_EMAIL=email, GIT_COMMITTER_EMAIL=email) if email else None
        self.git(args, env=env)
        sha = self.git(["rev-parse", "HEAD"])
        if checkout:
            self.git(["checkout", "-q", "main"])
        return sha

    def text(self):
        return open(self.file).read()

    def set(self, key, value):
        lines = self.text().split("\n")
        end = lines.index("---", 1)
        for i in range(1, end):
            if lines[i].split(":", 1)[0] == key:
                lines[i] = f"{key}: {value}"
                break
        else:
            lines.insert(end, f"{key}: {value}")
        open(self.file, "w").write("\n".join(lines))

    def row(self, branch, thread="demo-ui", module="ui", allow=""):
        t = self.text().replace("|---|---|---|---|---|---|\n", "|---|---|---|---|---|---|\n"
                                f"| {branch} | {module} | {thread} | works | | {allow} |\n", 1)
        open(self.file, "w").write(t)

    def module(self, name, paths, thread):
        t = self.text().replace("| Module | Paths | Thread | What it is |\n|---|---|---|---|\n",
                                "| Module | Paths | Thread | What it is |\n|---|---|---|---|\n"
                                f"| {name} | {paths} | {thread} | x |\n", 1)
        open(self.file, "w").write(t)

    def rev(self, ref):
        return self.git(["rev-parse", ref])

    def push(self, *refspec, env=None):
        e = dict(self.env, **(env or {}))
        return subprocess.run(["git", "push", "--dry-run", "origin"] + list(refspec), cwd=self.repo,
                              capture_output=True, text=True, env=e)


THREAD = {"CLAUDECODE": "1", "AGENTIC_ROLE": "thread"}


class LeadTest(unittest.TestCase):
    def setUp(self):
        self.e = Env()

    def tearDown(self):
        self.e.close()

    # ---- 1: project file and status ----

    def test_init_twice_keeps_file(self):
        self.e.set("max_threads", "3")
        before = self.e.text()
        r = self.e.run("init", "demo", self.e.repo)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.e.text(), before)
        self.assertIn("exists", r.stdout)
        self.assertIn("lead-gate", open(os.path.join(self.e.repo, ".git", "hooks", "pre-push")).read())

    def test_template_fields(self):
        p = json.loads(self.e.run("project", "--json").stdout)
        self.assertEqual(p["project"], "demo")
        self.assertEqual(p["lead"], "demo-lead")
        self.assertEqual(p["integration"], "integration")
        self.assertEqual(p["max_threads"], 5)
        self.assertEqual(p["push"], "lead")
        self.assertIn("# Demo: project file", self.e.text())

    def test_project_lookup(self):
        wt = os.path.join(self.e.dir, "wt")
        self.e.git(["worktree", "add", "-q", "-b", "FEAT/x", wt, "integration"])
        p = json.loads(self.e.run("project", wt, "--json").stdout)
        self.assertEqual(p["project"], "demo")
        other = os.path.join(self.e.dir, "other")
        self.e.git(["init", "-q", other], cwd=self.e.dir)
        p = json.loads(self.e.run("project", other, "--json").stdout)
        self.assertIsNone(p["project"])
        self.assertTrue(p["common"].endswith("other/.git"))
        plain = os.path.join(self.e.dir, "plain")
        os.makedirs(plain)
        self.assertEqual(json.loads(self.e.run("project", plain, "--json").stdout), {})
        r = self.e.run("status", cwd=other)
        self.assertEqual(r.returncode, 1)

    def test_status_states(self):
        e = self.e
        for b in ("FEAT/work", "FEAT/behind", "FEAT/landed", "FEAT/merged"):
            e.row(b)
        e.commit("FEAT/behind", {"src/b.txt": "b\n"})
        e.commit("FEAT/landed", {"src/l.txt": "l\n"})
        self.assertEqual(e.run("land", "FEAT/landed").returncode, 0)
        e.commit("FEAT/work", {"src/w.txt": "w\n"})
        e.commit("FEAT/merged", {"src/m.txt": "m\n"}, start="main")
        e.git(["push", "-q", "--no-verify", "origin", "FEAT/merged:main"])
        e.git(["fetch", "-q", "origin"])
        e.commit("FEAT/loose", {"src/u.txt": "u\n"})
        e.threads[:] = [{"name": "demo-ui", "folder": e.repo, "state": "idle"},
                        {"name": "demo-stray", "folder": e.repo, "state": "working"},
                        {"name": "demo-old", "folder": e.repo, "state": "stopped"}]
        e.write_thread_stub()
        s = json.loads(e.run("status", "--json").stdout)
        st = {r["branch"]: r["state"] for r in s["branches"]}
        self.assertTrue(st["FEAT/work"].startswith("in work, 1 commits ahead"), st)
        self.assertTrue(st["FEAT/behind"].startswith("behind the line by 1"), st)
        self.assertEqual(st["FEAT/landed"], "landed")
        self.assertEqual(st["FEAT/merged"], "merged into base")
        self.assertEqual(s["unplanned"], ["FEAT/loose"])
        self.assertEqual(s["threads_without_row"], ["demo-stray"])
        self.assertEqual(s["base_ahead"], 1)
        self.assertEqual(len(s["landed"]), 1)
        self.assertTrue(s["gate"])
        wt = os.path.join(e.dir, "wt")
        e.git(["worktree", "add", "-q", wt, "integration"])
        out = e.run("status").stdout
        self.assertIn("integration is checked out", out)

    # ---- 2: rules, check, land ----

    def land(self, branch, files, msg="FEAT: work", allow="", row=True, env=None, email=None):
        if row:
            self.e.row(branch, allow=allow)
        self.e.commit(branch, files, msg, email=email)
        return self.e.run("land", branch, env=env)

    def assertRule(self, r, rule, ok=False):
        if ok:
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertNotIn(f"FAIL {rule}:", r.stdout)
        else:
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn(f"FAIL {rule}:", r.stdout)

    def test_clean_land(self):
        e = self.e
        r = self.land("FEAT/ok", {"src/ok.txt": "ok\n"})
        self.assertRule(r, "any", ok=True)
        self.assertEqual(e.rev("integration"), e.rev("FEAT/ok"))
        self.assertIn("FEAT/ok", open(os.path.join(os.path.dirname(e.file), "landed.log")).read())
        self.assertIn("tell demo-lead", r.stdout)

    def test_planned(self):
        self.assertRule(self.land("FEAT/x", {"src/x.txt": "x"}, row=False), "planned")

    def test_owner(self):
        self.assertRule(self.land("FEAT/x", {"src/x.txt": "x"}, env=dict(THREAD, AGENTIC_THREAD="demo-net")),
                        "owner")
        self.assertRule(self.e.run("land", "FEAT/x", env=dict(THREAD, AGENTIC_THREAD="demo-ui")), "owner", ok=True)

    def test_name(self):
        self.assertRule(self.land("feature-x", {"src/x.txt": "x"}), "name")

    def test_never_push(self):
        self.e.set("never_push", "PLAN.md, local/")
        self.assertRule(self.land("FEAT/a", {"local/notes.txt": "x"}), "never_push")
        self.assertRule(self.land("FEAT/b", {"docs/PLAN.md": "x"}), "never_push")

    def test_attribution(self):
        self.assertRule(self.land("FEAT/a", {"src/a": "x"}, msg="FEAT: a\n\nCo-Authored-By: Claude <x@y>"),
                        "attribution")
        self.e.set("author", "test@example.org")
        self.assertRule(self.land("FEAT/b", {"src/b": "x"}, email="other@example.org"), "attribution")
        self.assertRule(self.land("FEAT/c", {"src/c": "x"}), "attribution", ok=True)

    def test_subject(self):
        self.assertRule(self.land("FEAT/a", {"src/a": "x"}, msg="add stuff"), "subject")
        self.assertRule(self.land("FEAT/b", {"src/b": "x"}, msg="WIP: FEAT: x"), "subject")

    def test_stray_and_waiver_limits(self):
        self.assertRule(self.land("FEAT/a", {"src/debug.log": "x"}), "stray")
        self.assertRule(self.land("FEAT/b", {"src/b.bak": "x"}, allow="stray (old file, owner 11-29)"), "stray",
                        ok=True)

    def test_top_level(self):
        self.assertRule(self.land("FEAT/a", {"Tools/gen.py": "x"}), "top_level")
        self.e.set("top_level", "Tools")
        self.assertRule(self.e.run("land", "FEAT/a"), "top_level", ok=True)

    def test_docs(self):
        self.assertRule(self.land("FEAT/a", {"PLAYTEST.md": "x"}, allow="top_level (x)"), "docs")
        self.assertRule(self.land("FEAT/b", {"src/README.md": "x"}), "docs", ok=True)

    def test_docs_count(self):
        self.e.set("docs", "README.md, docs/*.md")
        self.assertRule(self.land("FEAT/a", {"docs/a.md": "x", "docs/b.md": "y"}), "docs")

    def test_ask_first(self):
        self.assertRule(self.land("FEAT/a", {".github/workflows/x.yml": "x"}, allow="top_level (x)"), "ask_first")

    def test_pairs(self):
        self.e.set("pairs", "Assets: .meta")
        self.assertRule(self.land("FEAT/a", {"Assets/a.png": "x"}, allow="top_level (x)"), "pairs")
        self.assertRule(self.land("FEAT/b", {"Assets/b.png": "x", "Assets/b.png.meta": "m"},
                                  allow="top_level (x)"), "pairs", ok=True)

    def test_size_waiver_and_never_push_not_waivable(self):
        self.e.set("max_files", "2")
        files = {f"src/f{i}.txt": str(i) for i in range(3)}
        self.assertRule(self.land("FEAT/a", files), "size")
        self.assertRule(self.land("FEAT/b", files, allow="size (batch, owner 11-29)"), "size", ok=True)
        self.e.set("never_push", "secret.txt")
        r = self.land("FEAT/c", {"src/secret.txt": "x"}, allow="never_push (please), size")
        self.assertRule(r, "never_push")

    def test_pairs_not_counted_in_size(self):
        self.e.set("max_files", "2")
        self.e.set("pairs", "Assets: .meta")
        files = {"Assets/a.png": "x", "Assets/a.png.meta": "x", "Assets/b.png": "x", "Assets/b.png.meta": "x"}
        self.assertRule(self.land("FEAT/a", files, allow="top_level (x)"), "size", ok=True)

    def test_check_stamps_and_failing_check(self):
        e = self.e
        e.set("land_needs", "unit")
        e.set("check.unit", "test -f src/app.txt && echo $LEAD_PROJECT_DIR > ../seen")
        e.row("FEAT/a")
        e.commit("FEAT/a", {"src/a.txt": "x"})
        wt = os.path.join(e.dir, "wt")
        e.git(["worktree", "add", "-q", wt, "FEAT/a"])
        self.assertRule(e.run("land", "FEAT/a"), "checks")
        with open(os.path.join(wt, "src/a.txt"), "w") as f:
            f.write("changed")
        r = e.run("check", cwd=wt)
        self.assertIn("no stamp", r.stdout)
        self.assertEqual(os.listdir(os.path.join(os.path.dirname(e.file), "passed")), [])
        e.git(["checkout", "--", "src/a.txt"], cwd=wt)
        r = e.run("check", cwd=wt)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(os.listdir(os.path.join(os.path.dirname(e.file), "passed"))), 1)
        self.assertEqual(open(os.path.join(e.dir, "seen")).read().strip(), os.path.dirname(e.file))
        self.assertIn("passed before", e.run("check", cwd=wt).stdout)
        self.assertRule(e.run("land", "FEAT/a", cwd=wt), "checks", ok=True)
        e.set("check.unit", "exit 3")
        e.row("FEAT/b")
        e.commit("FEAT/b", {"src/b.txt": "x"})
        e.git(["checkout", "-q", "FEAT/b"], cwd=wt)
        r = e.run("check", cwd=wt)
        self.assertEqual(r.returncode, 1)
        self.assertRule(e.run("land", "FEAT/b"), "checks")

    def lock_setup(self, check):
        """A branch in a worktree whose check.unit is `check`; returns (worktree, the project's heavy.lock)."""
        e = self.e
        e.set("land_needs", "unit")
        e.set("check.unit", check)
        e.row("FEAT/a")
        e.commit("FEAT/a", {"src/a.txt": "x"})
        wt = os.path.join(e.dir, "wt")
        e.git(["worktree", "add", "-q", wt, "FEAT/a"])
        lock = os.path.join(os.path.dirname(e.file), "heavy.lock")
        open(lock, "w").close()
        return wt, lock

    def lead_under(self, wrap, wt, env=None):
        start = time.time()
        r = subprocess.run(wrap + [LEAD, "check"], cwd=wt, capture_output=True, text=True, timeout=60,
                           env=dict(self.e.env, **(env or {})))
        return r, time.time() - start

    def test_check_inside_its_own_lock_is_refused_at_once(self):
        wt, lock = self.lock_setup('flock "$LEAD_PROJECT_DIR/heavy.lock" true')
        r, took = self.lead_under(["flock", lock], wt)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertLess(took, 5)
        self.assertIn("refused: " + lock, r.stderr)
        self.assertIn("without flock around it", r.stderr)
        self.assertNotIn("check unit: flock", r.stdout)                 # nothing was started
        r, _ = self.lead_under([], wt)                                  # without the wrapper it passes
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_lock_the_command_hides_is_caught_while_it_waits(self):
        other = os.path.join(self.e.dir, "other.lock")
        open(other, "w").close()
        with open(os.path.join(self.e.dir, "lockpath"), "w") as f:
            f.write(other)
        wt, _ = self.lock_setup('flock "$(cat ../lockpath)" true')
        r, took = self.lead_under(["flock", other], wt)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertLess(took, 10)
        self.assertIn("refused: " + other, r.stdout)
        self.assertNotIn("passed", r.stdout)

    def test_waiting_for_another_threads_lock_says_who_holds_it(self):
        wt, lock = self.lock_setup('flock "$LEAD_PROJECT_DIR/heavy.lock" true')
        holder = subprocess.Popen(["flock", lock, "sleep", "4"], env=dict(self.e.env, AGENTIC_THREAD="demo-core"))
        try:
            time.sleep(0.5)
            r, took = self.lead_under([], wt, env={"LEAD_LOCK_REPORT": "1"})
        finally:
            holder.wait()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertGreater(took, 2)
        line = f"check unit: waiting for {lock}, held by thread demo-core (flock {lock} sleep 4)"
        self.assertIn(line, r.stdout)
        self.assertGreaterEqual(r.stdout.count(line), 2)                # again while it still waits
        self.assertIn("check unit: passed", r.stdout)

    def test_second_branch_rebases_then_lands(self):
        e = self.e
        e.row("FEAT/a")
        e.row("FEAT/b")
        e.commit("FEAT/a", {"src/a.txt": "a"})
        e.commit("FEAT/b", {"src/b.txt": "b"})
        self.assertEqual(e.run("land", "FEAT/a").returncode, 0)
        r = e.run("land", "FEAT/b")
        self.assertRule(r, "ff")
        self.assertIn("rebase", r.stdout)
        e.git(["checkout", "-q", "FEAT/b"])
        e.git(["rebase", "-q", "integration"])
        e.git(["checkout", "-q", "main"])
        self.assertEqual(e.run("land", "FEAT/b").returncode, 0)
        self.assertEqual(e.rev("integration"), e.rev("FEAT/b"))
        self.assertEqual(len(open(os.path.join(os.path.dirname(e.file), "landed.log")).read().splitlines()), 2)

    def test_land_refused_while_line_checked_out(self):
        e = self.e
        e.git(["worktree", "add", "-q", os.path.join(e.dir, "wt"), "integration"])
        self.assertRule(self.land("FEAT/a", {"src/a": "x"}), "ff")

    def test_warnings(self):
        e = self.e
        e.module("ui", "src/ui/", "demo-ui")
        e.text()
        t = e.text().replace("| Path | Rule | Owner |\n|---|---|---|\n",
                             "| Path | Rule | Owner |\n|---|---|---|\n| src/shared.txt | lead only | demo-lead |\n")
        open(e.file, "w").write(t)
        r = self.land("FEAT/a", {"src/net.txt": "x", "src/shared.txt": "y"})
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("module (warning)", r.stdout)
        self.assertIn("shared (warning)", r.stdout)

    # ---- 3: sign-off and the gate ----

    def landed(self, branch="FEAT/a", files=None):
        self.e.row(branch)
        self.e.commit(branch, files or {"src/a.txt": "a"})
        r = self.e.run("land", branch)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_agent_not_lead_refused(self):
        self.landed()
        r = self.e.push("FEAT/a", env=dict(THREAD, AGENTIC_THREAD="demo-ui"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("only demo-lead pushes here", r.stderr)
        r = self.e.push("FEAT/a", env={"AGENTIC_ROLE": "main"})
        self.assertNotEqual(r.returncode, 0)

    def test_lead_needs_signoff(self):
        self.landed()
        lead = dict(THREAD, AGENTIC_THREAD="demo-lead")
        r = self.e.push("FEAT/a", env=lead)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("signed", r.stderr)
        r = self.e.run("ready", "FEAT/a", "--note", "reviewer: fine", env=dict(THREAD, AGENTIC_THREAD="demo-ui"))
        self.assertIn("only demo-lead signs off", r.stderr)
        r = self.e.run("ready", "FEAT/a", "--note", "reviewer: fine", env=lead)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.e.push("FEAT/a", env=lead)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_signoff_rules(self):
        e = self.e
        e.row("FEAT/a")
        e.commit("FEAT/a", {"src/a.txt": "a"})
        r = e.run("ready", "FEAT/a", "--note", "x")
        self.assertRule(r, "on_line")
        e.run("land", "FEAT/a")
        e.commit("FEAT/m", {"src/m.txt": "m"}, start="main")
        e.git(["push", "-q", "--no-verify", "origin", "FEAT/m:main"])
        e.git(["fetch", "-q", "origin"])
        self.assertRule(e.run("ready", "FEAT/a", "--note", "x"), "base")

    def test_never_push_beats_handwritten_signoff(self):
        e = self.e
        e.set("never_push", "PLAN.md")
        e.row("FEAT/a")
        sha = e.commit("FEAT/a", {"PLAN.md": "x"})
        ready = os.path.join(os.path.dirname(e.file), "ready")
        with open(os.path.join(ready, sha), "w") as f:
            json.dump({"branch": "FEAT/a", "note": "forged"}, f)
        r = e.push("FEAT/a", env=dict(THREAD, AGENTIC_THREAD="demo-lead"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("never_push", r.stderr)

    def test_rewrite(self):
        e = self.e
        lead = dict(THREAD, AGENTIC_THREAD="demo-lead")
        self.landed()
        e.run("ready", "FEAT/a", "--note", "ok", env=lead)
        e.git(["push", "-q", "origin", "FEAT/a"])
        e.git(["fetch", "-q", "origin"])
        e.git(["checkout", "-q", "FEAT/a"])
        e.git(["commit", "-q", "--amend", "-m", "FEAT: work again"])
        e.git(["checkout", "-q", "main"])
        e.git(["update-ref", "refs/heads/integration", e.rev("FEAT/a")])
        e.run("ready", "FEAT/a", "--note", "ok", env=lead)
        r = e.push("-f", "FEAT/a", env=lead)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--rewrite", r.stderr)
        e.run("ready", "FEAT/a", "--note", "ok, owner said rewrite", "--rewrite", env=lead)
        self.assertEqual(e.push("-f", "FEAT/a", env=lead).returncode, 0)

    def test_by_hand(self):
        e = self.e
        e.commit("FEAT/h", {"src/h.txt": "h"})
        self.assertEqual(e.push("FEAT/h").returncode, 0)
        e.commit("FEAT/s", {"src/s.log": "h"})
        r = e.push("FEAT/s")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("stray", r.stderr)
        e.commit("odd-name", {"src/o.txt": "h"})
        self.assertIn("name", e.push("odd-name").stderr)

    def test_push_to_dot_passes(self):
        self.e.commit("FEAT/h", {"src/h.log": "h"})
        r = subprocess.run(["git", "push", ".", "FEAT/h:FEAT/copy"], cwd=self.e.repo, capture_output=True, text=True,
                           env=dict(self.e.env, **THREAD, AGENTIC_THREAD="demo-ui"))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_publish(self):
        e = self.e
        lead = dict(THREAD, AGENTIC_THREAD="demo-lead")
        self.landed()
        self.assertIn("no publish_as", e.run("ready", "--publish", "--note", "x", env=lead).stderr)
        e.set("publish_as", "playtest/today")
        self.assertEqual(e.run("ready", "--publish", "--note", "playtest", env=lead).returncode, 0)
        self.assertEqual(e.push("integration:playtest/today", env=lead).returncode, 0)

    def test_old_hook_chained_and_removed(self):
        e = self.e
        hooks = os.path.join(e.repo, ".git", "hooks")
        e.run("gate", "--remove")
        self.assertFalse(os.path.exists(os.path.join(hooks, "pre-push")))
        seen = os.path.join(e.dir, "old-hook-stdin")
        with open(os.path.join(hooks, "pre-push"), "w") as f:
            f.write(f"#!/bin/sh\ncat > {seen}\nexit 0\n")
        os.chmod(os.path.join(hooks, "pre-push"), 0o755)
        e.run("gate")
        self.assertTrue(os.path.exists(os.path.join(hooks, "pre-push.before-lead-gate")))
        e.commit("FEAT/h", {"src/h.txt": "h"})
        self.assertEqual(e.push("FEAT/h").returncode, 0)
        self.assertIn("refs/heads/FEAT/h " + e.rev("FEAT/h"), open(seen).read())
        e.run("gate", "--remove")
        self.assertIn(f"cat > {seen}", open(os.path.join(hooks, "pre-push")).read())
        self.assertFalse(os.path.exists(os.path.join(hooks, "pre-push.before-lead-gate")))

    def test_gate_without_lead_refuses(self):
        e = self.e
        e.commit("FEAT/h", {"src/h.txt": "h"})
        r = e.push("FEAT/h", env={"PATH": "/usr/bin:/bin"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("lead not found", r.stderr)

    def test_gate_holds_in_worktree(self):
        e = self.e
        wt = os.path.join(e.dir, "wt")
        e.row("FEAT/w")
        e.git(["worktree", "add", "-q", "-b", "FEAT/w", wt, "integration"])
        r = subprocess.run(["git", "push", "--dry-run", "origin", "FEAT/w"], cwd=wt, capture_output=True,
                           text=True, env=dict(e.env, **THREAD, AGENTIC_THREAD="demo-ui"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("only demo-lead", r.stderr)

    def spend_setup(self, usage):
        """claude-usage and inbox stubs, three threads (two in this repo) and their events."""
        e = self.e
        for tool, body in (("claude-usage", 'echo "$2" >> "$(dirname "$0")/usage.log"\n'
                                            'python3 -c "import json,sys; print(json.dumps({\'week_percent\': '
                                            'json.load(open(sys.argv[1])).get(sys.argv[2], 0)}))" '
                                            '"$(dirname "$0")/usage.json" "$2"\n'),
                           ("inbox", 'printf "%s|" "$@" >> "$(dirname "$0")/inbox.log"; echo >> "$(dirname "$0")/inbox.log"\n')):
            with open(os.path.join(e.bin, tool), "w") as f:
                f.write("#!/bin/sh\n" + body)
            os.chmod(os.path.join(e.bin, tool), 0o755)
        self.usage(usage)
        threads = os.path.join(e.dir, "data", "agentic", "threads")
        os.makedirs(threads, exist_ok=True)
        for name, folder in (("demo-lead", e.repo), ("demo-ui", os.path.join(e.repo, "src")), ("other", e.dir)):
            open(os.path.join(threads, name + ".md"), "w").write(f"---\nname: {name}\nfolder: {folder}\n---\n")
        start = datetime.strptime(re.search(r"^started: (\S+ \S+)", e.text(), re.M).group(1), "%Y-%m-%d %H:%M").timestamp()
        ev = [("demo-lead", "s-lead", start + 60), ("demo-ui", "s-ui", start + 120), ("demo-ui", "s-ui", start + 180),
              ("demo-ui", "s-old", start - 3600), ("other", "s-other", start + 60)]
        with open(os.path.join(e.dir, "data", "agentic", "durations.jsonl"), "w") as f:
            for t, sid, ts in ev:
                f.write(json.dumps({"ts": ts, "thread": t, "session": sid, "event": "step"}) + "\n")

    def usage(self, d):
        json.dump(d, open(os.path.join(self.e.bin, "usage.json"), "w"))

    def logged(self, name):
        try:
            return open(os.path.join(self.e.bin, name)).read().split("\n")[:-1]
        except OSError:
            return []

    def test_spend_sums_the_project_sessions_since_it_started_and_caches(self):
        e = self.e
        self.spend_setup({"s-lead": 2.5, "s-ui": 4, "s-old": 50, "s-other": 50})
        sp = json.loads(e.run("status", "--json").stdout)["spend"]
        self.assertEqual((sp["week_percent"], sp["sessions"], sp["budget"]), (6.5, 2, None))
        self.assertEqual(sorted(self.logged("usage.log")), ["s-lead", "s-ui"])
        self.assertIn("spend since ", e.run("status").stdout)
        self.assertEqual(len(self.logged("usage.log")), 2)             # unchanged transcripts: from the cache
        t = os.path.join(e.dir, ".claude", "projects", "x")
        os.makedirs(t)
        open(os.path.join(t, "s-ui.jsonl"), "w").write("{}\n")       # s-ui ran on
        self.usage({"s-lead": 2.5, "s-ui": 7})
        self.assertEqual(json.loads(e.run("status", "--json").stdout)["spend"]["week_percent"], 9.5)
        self.assertEqual(self.logged("usage.log")[2:], ["s-ui"])
        e.set("budget", "10")
        out = e.run("status").stdout
        self.assertIn("budget 10 % (95 % of it)", out)
        self.assertNotIn("over budget", out)
        self.assertNotIn("machine budget", out)
        with open(os.path.join(e.bin, "budget-line"), "w") as f:          # the main chat set one: shown apart
            f.write("cap: stop at 20 % of the week until midnight, now 13 % (7 points left)\n")
        self.assertIn("machine budget (thread budget, not this project's share): cap: stop at 20 %",
                      e.run("status").stdout)
        st = json.loads(e.run("status", "--json").stdout)
        self.assertEqual((st["spend"]["budget"], st["machine_budget"][:15]), (10, "cap: stop at 20"))
        asked = open(os.path.join(e.bin, "budget-args")).read().split()     # only caps that limit this project
        self.assertEqual(asked[:3], ["budget", "--line", "--for"])
        self.assertTrue(asked[3].startswith("/"), asked)

    def test_budget_thresholds_reach_the_main_chat_once_each(self):
        e = self.e
        e.set("budget", "10")
        self.spend_setup({"s-lead": 1, "s-ui": 3})
        t = os.path.join(e.dir, ".claude", "projects", "x")
        os.makedirs(t)
        tr = os.path.join(t, "s-ui.jsonl")
        steps = []
        for pct, n in ((3, 0), (5, 1), (6, 1), (12, 2)):
            self.usage({"s-lead": 1, "s-ui": pct - 1})
            open(tr, "a").write("{}\n")
            os.utime(tr, (n + pct, n + pct))
            e.run("stopped", "demo-lead", "done", "x")                  # the lead's stop checks too
            steps.append(self.logged("inbox.log"))
        self.assertEqual([len(x) for x in steps], [0, 1, 1, 2])
        self.assertEqual(steps[1][0], "add|--wake|needs|lead|demo: 5 % of a week spent, budget 10 %|")
        self.assertEqual(steps[3][1], "add|--wake|needs|lead|demo: 12 % of a week spent, budget 10 %|")  # 80 and 100: one line
        self.assertIn("over budget: 12 % of a week spent", e.run("status").stdout)
        e.set("budget", "30")                                            # a new budget counts again
        e.run("stopped", "demo-ui", "paused 1/2", "x")
        self.assertEqual(len(self.logged("inbox.log")), 2)
        self.usage({"s-lead": 1, "s-ui": 15})
        open(tr, "a").write("{}\n")
        e.run("stopped", "demo-ui", "paused 1/2", "x")
        self.assertEqual(self.logged("inbox.log")[2], "add|--wake|needs|lead|demo: 16 % of a week spent, budget 30 %|")

    def test_a_failed_price_is_asked_again(self):
        e = self.e
        self.spend_setup({"s-lead": 2.5, "s-ui": 4})
        tool = os.path.join(e.bin, "claude-usage")
        good = open(tool).read()
        with open(tool, "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        self.assertEqual(json.loads(e.run("status", "--json").stdout)["spend"]["week_percent"], 0)
        with open(tool, "w") as f:
            f.write(good)
        self.assertEqual(json.loads(e.run("status", "--json").stdout)["spend"]["week_percent"], 6.5)

    def test_a_budget_line_the_inbox_did_not_take_is_sent_again(self):
        e = self.e
        e.set("budget", "10")
        self.spend_setup({"s-lead": 1, "s-ui": 11})
        tool = os.path.join(e.bin, "inbox")
        good = open(tool).read()
        with open(tool, "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        e.run("stopped", "demo-ui", "done", "x")
        with open(tool, "w") as f:
            f.write(good)
        for _ in range(2):
            e.run("stopped", "demo-ui", "done", "x")
        self.assertEqual(len(self.logged("inbox.log")), 1)

    def test_a_stop_does_not_wait_for_another_ones_budget_line(self):
        e = self.e
        e.set("budget", "10")
        self.spend_setup({"s-lead": 1, "s-ui": 11})
        with open(os.path.join(os.path.dirname(e.file), ".budget.lock"), "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            r = subprocess.run([os.path.join(e.bin, "lead"), "stopped", "demo-ui", "done", "x"], cwd=e.repo, env=e.env,
                               capture_output=True, text=True, timeout=10)
        self.assertEqual((r.returncode, r.stderr, self.logged("inbox.log")), (0, "", []))
        e.run("stopped", "demo-ui", "done", "x")
        self.assertEqual(len(self.logged("inbox.log")), 1)

    def test_many_stops_at_once_are_all_logged(self):
        e = self.e
        ps = [subprocess.Popen([os.path.join(e.bin, "lead"), "stopped", "demo-ui", "done", f"n{i}"], cwd=e.repo,
                               env=e.env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True) for i in range(40)]
        errors = [x for x in (p.communicate()[1] for p in ps) if x]
        self.assertEqual(errors, [])
        with open(os.path.join(os.path.dirname(e.file), "stops.log")) as f:
            self.assertEqual(sorted(l.split()[-1] for l in f), sorted(f"n{i}" for i in range(40)))

    def test_without_a_budget_a_stop_prices_nothing(self):
        self.spend_setup({"s-lead": 1})
        self.e.run("stopped", "demo-ui", "done", "x")
        self.assertEqual(self.logged("usage.log"), [])

    def test_stops_of_builders_go_to_the_log(self):
        e = self.e
        wt = os.path.join(e.dir, "wt")
        e.git(["worktree", "add", "-q", "-b", "FEAT/s", wt, "integration"])
        self.assertEqual(e.run("stopped", "demo-ui", "paused 2/5", "built the menu", "--folder", wt).returncode, 0)
        self.assertEqual(e.run("stopped", "demo-ui", "done", "menu landed").returncode, 0)
        for who, label in (("demo-lead", "done"), ("demo-ui", "needs"), ("demo-ui", "questions")):
            self.assertEqual(e.run("stopped", who, label, "x").returncode, 1)
        other = os.path.join(e.dir, "other")
        e.git(["init", "-q", other], cwd=e.dir)
        self.assertEqual(e.run("stopped", "x", "done", "y", "--folder", other).returncode, 1)
        s = json.loads(e.run("status", "--json").stdout)
        self.assertEqual(len(s["stops"]), 2)
        self.assertRegex(s["stops"][0], r"^\d{4}-\d\d-\d\d \d\d:\d\d demo-ui \[paused 2/5\] built the menu$")
        self.assertIn("last stops of building threads", e.run("status").stdout)

    # -- the lead waits for its own threads (the owner, 2026-12-18)
    def lead_at_rest(self, ago, signal="paused 3/8", others=(), detail="17 of 28 steps landed."):
        """The lead idle for `ago` minutes; others: (name, state in thread list, progress state, signal, minutes ago)."""
        e = self.e
        d = os.path.join(e.dir, "state", "agentic", "progress")
        t = os.path.join(e.dir, "data", "agentic", "threads")
        os.makedirs(d, exist_ok=True)
        os.makedirs(t, exist_ok=True)
        rows = [("demo-lead", "idle", "idle", signal, ago)] + list(others)
        e.threads = [{"name": n, "folder": e.repo, "state": st} for n, st, *_ in rows]
        e.write_thread_stub()
        for n, st, ps, sig, mins in rows:
            with open(os.path.join(t, n + ".md"), "w") as f:
                f.write(f"---\nname: {n}\nfolder: {e.repo}\n---\n")
            with open(os.path.join(d, n + ".json"), "w") as f:
                json.dump({"name": n, "state": ps, "signal": sig, "detail": detail, "at": time.time() - mins * 60}, f)

    UI_WORKS = ("demo-ui", "working", "working", None, 0)

    def inbox_stub(self):
        p = os.path.join(self.e.bin, "inbox")
        with open(p, "w") as f:
            f.write('#!/bin/sh\nfor a; do printf "%s|" "$a"; done >> "$(dirname "$0")/inbox.log"\n'
                    'echo >> "$(dirname "$0")/inbox.log"\n')
        os.chmod(p, 0o755)

    def told(self):
        try:
            return open(os.path.join(self.e.bin, "inbox.log")).read().splitlines()
        except OSError:
            return []

    def stop_lead(self, label, text="17 of 28 steps landed."):
        return self.e.run("stopped", "demo-lead", label, text).returncode

    def test_a_lead_that_waits_for_its_threads_goes_to_the_log(self):
        self.lead_at_rest(0, others=[self.UI_WORKS])
        self.assertEqual(self.stop_lead("paused 3/8"), 0)
        self.assertEqual(self.stop_lead("paused 3/8", "11 of 16 steps landed, and nothing waits for the owner."), 0)
        self.assertIn("demo-lead [paused 3/8] 17 of 28", self.e.run("status").stdout)
        for label in ("done", "idle", "needs", "questions"):
            self.assertEqual(self.stop_lead(label), 1)
        for text in ("Shall I push it?", "The form only needs you to press Submit.", "Waiting on the owner for the tile.",
                     "It waits only for the owner's art answer before I push it."):
            self.assertEqual(self.stop_lead("paused 3/8", text), 1, text)

    def test_a_lead_that_stops_with_nobody_at_work_reaches_the_main_chat(self):
        for other in (("demo-ui", "idle", "idle", "paused 1/2", 1), ("demo-ui", "stopped", "working", None, 1)):
            self.lead_at_rest(0, others=[other])
            self.assertEqual(self.stop_lead("paused 3/8"), 1)
        self.e.threads = []
        self.e.write_thread_stub()
        self.assertEqual(self.stop_lead("paused 3/8"), 1)

    def test_a_sleep_before_the_first_look_does_not_count(self):
        self.inbox_stub()
        self.lead_at_rest(600, others=[self.UI_WORKS])      # the lid shut within 5 minutes of its pause
        self.e.run("waits", "--slept", str(598 * 60))
        self.assertEqual(self.told(), [])

    def test_a_stuck_lead_is_told_once_per_wait(self):
        self.inbox_stub()
        self.lead_at_rest(85, others=[self.UI_WORKS])
        self.e.run("waits")
        self.assertEqual(self.told(), [])
        self.lead_at_rest(95, others=[self.UI_WORKS])
        for _ in range(3):
            self.e.run("waits")
        self.assertEqual(len(self.told()), 1)
        self.assertRegex(self.told()[0], r"^add\|--wake\|stuck\|lead\|'demo-lead' has waited 95 min while demo-ui works; "
                                         r"its last words: 17 of 28 steps landed\.\|$")
        self.lead_at_rest(94, others=[self.UI_WORKS])       # it had a turn since: a new wait
        self.e.run("waits", "--slept", "0")
        self.assertEqual(len(self.told()), 1)               # (older than the report: the same wait)

    def test_a_lead_whose_threads_all_stopped_is_told_after_half_an_hour(self):
        self.inbox_stub()
        self.lead_at_rest(60, others=[("demo-ui", "idle", "idle", "paused 1/2", 25)])
        self.e.run("waits")
        self.assertEqual(self.told(), [])
        self.lead_at_rest(60, others=[("demo-ui", "idle", "idle", "paused 1/2", 31)])
        self.e.run("waits")
        self.assertIn("none of its threads works any more", self.told()[0])

    def test_what_is_no_stuck_lead(self):
        self.inbox_stub()
        e = self.e
        self.lead_at_rest(200, others=[("demo-ui", "idle", "idle", "needs", 190)])      # waits for the owner, told
        e.run("waits")
        self.lead_at_rest(200, signal="done", others=[self.UI_WORKS])
        e.run("waits")
        self.lead_at_rest(200, others=[self.UI_WORKS])
        e.threads[0]["state"] = "left open"                                           # after a shutdown
        e.write_thread_stub()
        e.run("waits")
        self.lead_at_rest(0, others=[("demo-ui", "idle", "idle", "paused 1/2", 0)])
        self.stop_lead("paused 3/8")                                                  # the main chat got this one
        self.assertEqual(json.loads(open(os.path.join(os.path.dirname(e.file), "lead-told.json")).read())["told"] > 0, True)
        self.assertEqual(self.told(), [])

    def test_suspend_and_a_budget_pause_are_no_waiting_time(self):
        self.inbox_stub()
        self.lead_at_rest(20, others=[self.UI_WORKS])
        self.e.run("waits")
        p = os.path.join(self.e.dir, "state", "agentic", "progress", "demo-lead.json")
        g = json.load(open(p))
        told = os.path.join(os.path.dirname(self.e.file), "lead-told.json")
        g["at"] -= 100 * 60                                                             # 120 min, 60 of them asleep
        json.dump(g, open(p, "w"))
        json.dump({"since": g["at"], "slept": 0}, open(told, "w"))
        self.e.run("waits", "--slept", "3600")
        self.assertEqual(self.told(), [])
        b = os.path.join(self.e.dir, "state", "agentic", "budget-told.json")
        json.dump({"caps": {"c": {"paused": {"demo-ui": time.time() + 600}}}}, open(b, "w"))
        self.lead_at_rest(300, others=[("demo-ui", "idle", "idle", "paused 1/2", 200)])
        self.e.run("waits")
        os.remove(b)
        self.e.run("waits")                                                             # the clock began again
        self.assertEqual(self.told(), [])

    def test_start_calls_thread(self):
        e = self.e
        r = e.run("start", "other", e.repo, "--", "take", "stock")
        self.assertIn("already project 'demo'", r.stderr)
        r = e.run("start", "demo", e.repo, "--", "take", "stock")
        self.assertEqual(r.returncode, 0, r.stderr)
        log = open(os.path.join(e.bin, "thread.log")).read()
        self.assertIn(f"thread start demo-lead {os.path.realpath(e.repo)} --profile lead -- take stock", log)


PLAN = """# Plan

## 3. Rules

| # | Rule |
|---|---|
| 1 | not a step |

## 8. Steps

### 8.0 Order

| Part of | What |
|---|---|
| 1, 2 | one after the other |
| 3a | the first half of 3 |
| 3b | the rest of 3 |

### 8.1 Version 1

| # | Step | Check |
|---|---|---|
| 1 | Workspace, empty crates | builds |
| 2 | Types | round trip |
| 3 | Storage: files and recovery | damage test |
| 4 | README | read by one person |
"""


class PlanTotalTest(unittest.TestCase):
    """`lead total`: the plan's steps that landed, from the plan's own step table (consult 2026-12-03)."""

    def setUp(self):
        self.e = Env()
        with open(os.path.join(self.e.repo, "PLAN.md"), "w") as f:
            f.write(PLAN)

    def tearDown(self):
        self.e.close()

    def row(self, branch, done, thread="demo-ui"):
        t = self.e.text().replace("|---|---|---|---|---|---|\n", "|---|---|---|---|---|---|\n"
                                  f"| {branch} | ui | {thread} | {done} | | |\n", 1)
        open(self.e.file, "w").write(t)

    def total(self):
        return json.loads(self.e.run("total", "--json").stdout)

    def test_no_plan_or_no_step_table_says_so(self):
        os.remove(os.path.join(self.e.repo, "PLAN.md"))
        t = self.total()
        self.assertIn("no plan at", t["error"])
        with open(os.path.join(self.e.repo, "PLAN.md"), "w") as f:
            f.write("# Plan\n\nJust prose, no table.\n")
        self.assertIn("no step table", self.total()["error"])
        r = self.e.run("status")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("plan steps: no step table"), r.stdout)

    def test_landings_count_toward_the_plan_and_parts_need_all_parts(self):
        e = self.e
        self.assertEqual(self.total()["total"], 4)                 # the rules table under "3. Rules" is no step
        self.assertIn("4 plan steps, none recorded", self.total()["line"])  # no false "0 of 4"
        self.row("FEAT/types", "1, 2: workspace and types")
        e.commit("FEAT/types", {"src/t.txt": "t\n"})
        r = e.run("land", "FEAT/types")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("2 of 4 plan steps landed", r.stdout)
        self.assertIn("recorded plan step 1, 2 as landed", r.stdout)
        self.assertIn("[1, 2; 2 of 4 plan steps landed]", open(os.path.join(os.path.dirname(e.file),
                                                                            "landed.log")).read())
        self.row("FEAT/readme", "4: readme", thread="demo-docs")
        self.row("FEAT/files", "3a: files")                         # a new row goes on top: lands first
        e.commit("FEAT/readme", {"src/r.txt": "r\n"})
        t = self.total()
        self.assertEqual(t["in_work"], ["3a (demo-ui)", "4 (demo-docs)"])
        self.assertEqual(t["next"], "FEAT/readme (demo-docs, 4)")   # FEAT/files has no commit yet
        e.commit("FEAT/files", {"src/f.txt": "f\n"})
        self.assertEqual(e.run("land", "FEAT/files").returncode, 0)
        t = self.total()
        self.assertEqual(len(t["landed"]), 2)                       # 3a alone is not step 3
        self.assertEqual(t["parts"], ["3 (3a of 3a, 3b)"])
        self.row("FEAT/rest", "the rest")
        e.commit("FEAT/rest", {"src/x.txt": "x\n"})
        self.assertEqual(e.run("land", "FEAT/rest", "--step", "3b").returncode, 0)
        self.assertEqual(self.total()["landed"], ["1", "2", "3"])
        first = e.run("status").stdout.splitlines()[0]
        self.assertTrue(first.startswith("3 of 4 plan steps landed"), first)

    def test_now_follows_the_count_reaches_the_bar_cache_and_goes_once_its_step_landed(self):
        e = self.e
        e.run("step", "1", "2")
        r = e.run("now", "step 3: files done, recovery test runs, review 1 of 2")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout, r"^2 of 4 plan steps landed; now \(\w+ \d\d:\d\d\): step 3: files done, recovery "
                                   r"test runs, review 1 of 2; in work: none")
        self.assertIn("; now (", e.run("status").stdout.splitlines()[0])
        bar = json.load(open(os.path.join(e.dir, "state", "agentic", "leads.json")))["demo"]
        self.assertEqual((bar["landed"], bar["total"], bar["now"]),
                         (2, 4, "step 3: files done, recovery test runs, review 1 of 2"))
        e.run("step", "3a", "3b")                                   # step 3 landed: its words are history
        self.assertNotIn("now (", self.total()["line"])
        bar = json.load(open(os.path.join(e.dir, "state", "agentic", "leads.json")))["demo"]
        self.assertEqual((bar["landed"], bar["now"]), (3, ""))
        e.run("now", "--clear")
        self.assertNotEqual(e.run("now").returncode, 0)

    def test_steps_by_hand_and_taken_back(self):
        e = self.e
        r = e.run("step", "1", "3a", "3b")
        self.assertTrue(r.stdout.startswith("2 of 4 plan steps landed"), r.stdout)
        self.assertTrue(e.run("step", "3b", "--undo").stdout.startswith("1 of 4"))
        r = e.run("step", "9")
        self.assertEqual(r.returncode, 1)
        self.assertIn("9 is no step", r.stderr)
        out = e.run("total", "--all").stdout
        self.assertTrue(out.startswith("demo: 1 of 4 plan steps landed"), out)


if __name__ == "__main__":
    unittest.main()
