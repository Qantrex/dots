#!/usr/bin/env python3
"""Tests for bin/.local/bin/lead: the project file, status, the team-ready rules, check, land, sign-off and the
push gate.

Run: python3 tests/test_lead.py

Everything runs in a throwaway HOME and XDG folders with temp git repos and a bare repo as the remote; pushes
are `git push --dry-run`, which runs the pre-push hook. `thread` is a stand-in script on PATH.
"""
import json
import os
import shutil
import subprocess
import tempfile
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

    def test_start_calls_thread(self):
        e = self.e
        r = e.run("start", "other", e.repo, "--", "take", "stock")
        self.assertIn("already project 'demo'", r.stderr)
        r = e.run("start", "demo", e.repo, "--", "take", "stock")
        self.assertEqual(r.returncode, 0, r.stderr)
        log = open(os.path.join(e.bin, "thread.log")).read()
        self.assertIn(f"thread start demo-lead {os.path.realpath(e.repo)} --profile lead -- take stock", log)


if __name__ == "__main__":
    unittest.main()
