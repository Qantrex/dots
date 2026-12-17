#!/usr/bin/env python3
"""Tests for the home machine of threads in bin/.local/bin/thread: takeover from the other machine (awake: released
there; away: from the copy Syncthing brought), the refusals, and giving a thread up after a takeover while away.

Two throwaway homes, "lap" and "pc". Each has stubs for tmux, `claude agents` and `inbox`, and a `peer` stub that runs
the other home's `thread` the way `peer thread <host> ...` would. Nothing reaches a real machine or tmux session.

Run: python3 -m pytest -q tests/test_thread_home.py
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

THREAD = os.environ.get("THREAD_BIN") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", ".local",
                                                      "bin", "thread")
S = "0b1c2d3e-0000-4000-8000-00000000000a"
OTHER = {"lap": "pc", "pc": "lap"}

PEER_STUB = r'''#!/usr/bin/env python3
import json, os, subprocess, sys
me, root, thread = {me!r}, {root!r}, {thread!r}
other = {other!r}
if os.path.exists(os.path.join(root, other + "-off")):
    print("peer: unreachable", file=sys.stderr); sys.exit(75)
args = sys.argv[1:]
assert args[0] == "thread" and args[1] == other, args
sub, rest = args[2], args[3:]
if sub == "release":
    rest = [rest[0], me]
env = json.load(open(os.path.join(root, other + ".env.json")))
r = subprocess.run([sys.executable, thread, sub, *rest], env=env, stdin=subprocess.DEVNULL)
sys.exit(r.returncode)
'''


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


class Machine:
    def __init__(self, root, me):
        self.me, self.root = me, root
        self.dir = os.path.join(root, me)
        self.data = os.path.join(self.dir, "data", "agentic")
        self.threads = os.path.join(self.data, "threads")
        self.projects = os.path.join(self.dir, ".claude", "projects")
        self.work = os.path.join(root, "work")                   # the thread's folder, on both machines
        bin_ = os.path.join(self.dir, "stubbin")
        local = os.path.join(self.dir, ".local", "bin")
        for d in (self.threads, self.projects, bin_, local, self.work):
            os.makedirs(d, exist_ok=True)
        self.agents = os.path.join(self.dir, "agents.json")
        self.inbox = os.path.join(self.dir, "inbox-added")
        with open(self.agents, "w") as f:
            json.dump([], f)
        stubs = {os.path.join(bin_, "tmux"): "#!/bin/sh\nexit 0\n",
                 os.path.join(local, "claude"): f"#!/bin/sh\ncat {self.agents}\n",
                 os.path.join(local, "inbox"): f'#!/bin/sh\necho "$*" >> {self.inbox}\n',
                 os.path.join(local, "peer"): PEER_STUB.format(me=me, root=root, thread=THREAD, other=OTHER[me])}
        for p, body in stubs.items():
            with open(p, "w") as f:
                f.write(body)
            os.chmod(p, 0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTIC_", "CLAUDE"))}
        self.env.update(HOME=self.dir, XDG_DATA_HOME=os.path.join(self.dir, "data"),
                        XDG_STATE_HOME=os.path.join(self.dir, "state"), XDG_CACHE_HOME=os.path.join(self.dir, "cache"),
                        XDG_CONFIG_HOME=os.path.join(self.dir, ".config"), THREAD_HOST=me,
                        PATH=bin_ + os.pathsep + os.environ["PATH"])
        with open(os.path.join(root, me + ".env.json"), "w") as f:
            json.dump(self.env, f)

    def thread(self, *args):
        return subprocess.run([sys.executable, THREAD, *args], capture_output=True, text=True, env=self.env)

    def state(self, name, session=S, status="stopped", extra=(), folder=None):
        fm = [f"name: {name}", f"folder: {folder or self.work}", "model: opus", f"status: {status}",
              f"session: {session}", "started: 2026-01-05 11:00", "updated: 2026-01-05 11:00", *extra]
        with open(os.path.join(self.threads, name + ".md"), "w") as f:
            f.write("---\n" + "\n".join(fm) + "\n---\n\n## Goal\ndemo\n\n## Now\nworking on it\n")

    def front(self, name, where=None):
        p = os.path.join(where or self.threads, name + ".md")
        text = open(p).read().split("---\n")[1]
        return dict(l.split(": ", 1) for l in text.splitlines() if ": " in l)

    def transcript(self, session=S, lines=3, project="-work"):
        d = os.path.join(self.projects, project)
        os.makedirs(os.path.join(d, session, "tool-results"), exist_ok=True)
        with open(os.path.join(d, session, "tool-results", "r1.txt"), "w") as f:
            f.write("result")
        p = os.path.join(d, session + ".jsonl")
        with open(p, "w") as f:
            for i in range(lines):
                f.write(json.dumps({"type": "user", "n": i}) + "\n")
        return p

    def sync_to(self, other):
        """What Syncthing does: this machine's state files and transcripts as the other's read-only copy."""
        dest = os.path.join(other.data, "peers", self.me)
        shutil.rmtree(dest, ignore_errors=True)
        shutil.copytree(self.threads, os.path.join(dest, "threads"))
        shutil.copytree(self.projects, os.path.join(dest, "projects"))

    def busy(self, session=S):
        with open(self.agents, "w") as f:
            json.dump([{"sessionId": session, "state": "busy"}], f)


class HomeTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="thread-home-")
        self.lap, self.pc = Machine(self.root, "lap"), Machine(self.root, "pc")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def on_pc(self, status="stopped", lines=3):
        self.pc.state("demo", status=status)
        p = self.pc.transcript(lines=lines)
        self.pc.sync_to(self.lap)
        return p

    def test_takeover_from_an_awake_machine_moves_the_thread_and_its_transcript(self):
        src = self.on_pc()
        want = sha(src)
        r = self.lap.thread("resume", "demo")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("stopped on pc and moved here", r.stdout)
        here = self.lap.front("demo")
        self.assertEqual((here["home"], here["gen"]), ("lap", "1"))
        self.assertTrue(here["taken"].startswith("pc "))
        got = os.path.join(self.lap.projects, "-work", S + ".jsonl")
        self.assertEqual(sha(got), want)
        self.assertTrue(os.path.exists(os.path.join(self.lap.projects, "-work", S, "tool-results", "r1.txt")))
        there = self.pc.front("demo")
        self.assertEqual((there["home"], there["status"], there["gen"]), ("lap", "moved", "1"))
        self.assertFalse(os.path.exists(src))                          # out of ~/.claude/projects: counted once
        self.assertTrue(os.path.exists(os.path.join(self.pc.data, "moved", S, S + ".jsonl")))
        r = self.pc.thread("home", S)                                   # the prompt hook there refuses
        self.assertEqual(r.returncode, 1)
        self.assertIn("moved to lap", r.stdout)
        self.assertNotIn("demo", self.pc.thread("list").stdout)        # it no longer shows as a thread there

    def test_and_back_again(self):
        self.on_pc()
        self.assertEqual(self.lap.thread("resume", "demo").returncode, 0)
        self.lap.sync_to(self.pc)
        r = self.pc.thread("resume", "demo")
        self.assertEqual(r.returncode, 0, r.stderr)
        here = self.pc.front("demo")
        self.assertEqual((here["home"], here["gen"]), ("pc", "2"))     # each release raises the claim once
        self.assertTrue(os.path.exists(os.path.join(self.pc.projects, "-work", S + ".jsonl")))
        self.assertEqual(self.lap.front("demo")["status"], "moved")

    def test_mid_turn_there_waits_and_changes_nothing(self):
        src = self.on_pc(status="running")
        self.pc.busy()
        r = self.lap.thread("resume", "demo")
        self.assertEqual(r.returncode, 3)
        self.assertIn("in the middle of a turn on pc", r.stderr)
        self.assertTrue(os.path.exists(src))
        self.assertNotIn("home", self.pc.front("demo"))
        self.assertFalse(os.path.exists(os.path.join(self.lap.threads, "demo.md")))

    def test_away_and_maybe_working_asks_first_then_takes_the_copy(self):
        self.on_pc(status="running")
        open(os.path.join(self.root, "pc-off"), "w").close()
        r = self.lap.thread("resume", "demo")
        self.assertEqual(r.returncode, 5)
        self.assertIn("Ask the owner first", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.lap.threads, "demo.md")))
        r = self.lap.thread("resume", "demo", "--take")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("taken from the copy of pc", r.stdout)
        here = self.lap.front("demo")
        self.assertEqual((here["home"], here["gen"]), ("lap", "1"))
        self.assertTrue(os.path.exists(os.path.join(self.lap.projects, "-work", S + ".jsonl")))

    def test_the_machine_that_was_away_gives_the_thread_up_and_tells_what_the_copy_missed(self):
        self.on_pc(status="running", lines=3)
        open(os.path.join(self.root, "pc-off"), "w").close()
        self.assertEqual(self.lap.thread("resume", "demo", "--take").returncode, 0)
        os.remove(os.path.join(self.root, "pc-off"))
        with open(os.path.join(self.pc.projects, "-work", S + ".jsonl"), "a") as f:   # worked on before it slept
            f.write(json.dumps({"type": "assistant", "n": 9}) + "\n")
        self.lap.sync_to(self.pc)
        r = self.pc.thread("home", S)                                   # before the check: prompts refused
        self.assertEqual(r.returncode, 1)
        self.assertIn("taken over by lap", r.stdout)
        r = self.pc.thread("home", "--check")
        self.assertEqual(r.returncode, 0, r.stderr)
        there = self.pc.front("demo")
        self.assertEqual((there["home"], there["status"]), ("lap", "moved"))
        told = open(self.pc.inbox).read()
        self.assertIn("--wake", told)
        self.assertIn("bytes more transcript", told)
        self.assertTrue(os.path.exists(os.path.join(self.pc.data, "moved", S, S + ".jsonl")))

    def test_a_different_thread_with_the_same_name_stays_put(self):
        self.on_pc()
        self.lap.state("demo", session="0b1c2d3e-0000-4000-8000-00000000000b")
        self.assertIn("demo: here", self.lap.thread("home").stdout)

    def test_standing_threads_and_missing_folders_are_refused(self):
        self.pc.state("fixes")
        self.pc.state("far", folder=os.path.join(self.root, "only-on-pc"))
        self.pc.sync_to(self.lap)
        r = self.lap.thread("resume", "fixes")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("standing thread of pc", r.stderr)
        r = self.lap.thread("resume", "far")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("isn't on this machine", r.stderr)
        self.assertNotIn("home", self.pc.front("far"))

    def test_a_copy_older_than_the_claim_here_is_ignored(self):
        self.on_pc()
        self.assertEqual(self.lap.thread("resume", "demo").returncode, 0)
        # the pc's copy here is still the old one (Syncthing hasn't brought the release yet): it must not win back
        self.assertIn("demo: here", self.lap.thread("home").stdout)

    def test_security_and_silent_threads_never_travel(self):
        two, three = S[:-1] + "2", S[:-1] + "3"
        self.lap.state("demo")
        self.lap.state("cyber-lab", session=two)
        self.lap.state("quiet", session=three, extra=["report: none"])
        self.lap.state("old", session=S[:-1] + "4", status="archived")
        r = self.lap.thread("travel", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        j = json.loads(r.stdout)
        self.assertEqual(sorted(j["names"]), ["demo", "old"])     # an archived thread's state still says where it is
        self.assertEqual(j["sessions"], [S])


if __name__ == "__main__":
    unittest.main()
