#!/usr/bin/env python3
"""Tests for bin/.local/bin/thread: the durations log, `thread durations`, `thread send`.

Run: python3 tests/test_thread.py

Everything runs in a throwaway HOME and XDG folders. Only commands that never touch tmux are used (step,
signal, durations), or `watch` and `send` with tmux, `claude agents` and `inbox` stubbed, so the real threads and
the main chat are never typed into.
"""
import glob
import importlib.machinery
import importlib.util
import json
import shlex
import time
import re
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

THREAD = os.environ.get("THREAD_BIN") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", ".local",
                                                      "bin", "thread")
T0 = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc).timestamp()   # all test times are T0 + seconds


def iso(sec):
    return datetime.fromtimestamp(T0 + sec, timezone.utc).isoformat().replace("+00:00", "Z")


class Env:
    """A throwaway home with one thread state file and helpers to write transcripts and events."""

    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="thread-test-")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTIC_", "CLAUDE"))}
        self.env.update(HOME=self.dir, XDG_DATA_HOME=os.path.join(self.dir, "data"),
                        XDG_STATE_HOME=os.path.join(self.dir, "state"), XDG_CACHE_HOME=os.path.join(self.dir, "cache"),
                        XDG_CONFIG_HOME=os.path.join(self.dir, ".config"),
                        # claude-usage never reaches the homelab or another machine from a test
                        USAGE_HOMELAB_BIN=os.path.join(self.dir, "no-homelab-agent"),
                        USAGE_PEER_BIN=os.path.join(self.dir, "no-peer"))
        self.threads = os.path.join(self.dir, "data", "agentic", "threads")
        self.log = os.path.join(self.dir, "data", "agentic", "durations.jsonl")
        self.projects = os.path.join(self.dir, ".claude", "projects", "-tmp-demo")
        os.makedirs(self.threads)
        os.makedirs(self.projects)

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def state(self, name, session, status="running", progress="", origin="", profile=""):
        fm = [f"name: {name}", "folder: /tmp", "model: opus", f"status: {status}"]
        fm += [f"origin: {origin}"] if origin else []
        fm += [f"profile: {profile}"] if profile else []
        fm += [f"session: {session}", "started: 2026-01-05 11:00", "updated: 2026-01-05 11:00"]
        fm += [f"progress: {progress}"] if progress else []
        with open(os.path.join(self.threads, name + ".md"), "w") as f:
            f.write("---\n" + "\n".join(fm) + "\n---\n\n## Goal\ndemo\n")

    def transcript(self, session, entries):
        path = os.path.join(self.projects, session + ".jsonl")
        with open(path, "w") as f:
            for e in entries:
                f.write(json.dumps(e) + "\n")
        return path

    def events(self, events):
        os.makedirs(os.path.dirname(self.log), exist_ok=True)
        with open(self.log, "w") as f:
            for e in events:
                f.write(json.dumps(dict({"model": "opus"}, **dict(e, ts=T0 + e["ts"]))) + "\n")

    def logged(self):
        try:
            with open(self.log) as f:
                return [json.loads(l) for l in f]
        except OSError:
            return []

    def run(self, *args):
        r = subprocess.run([sys.executable, THREAD, *args], capture_output=True, text=True, env=self.env)
        if r.returncode:
            raise AssertionError(f"thread {' '.join(args)} failed: {r.stderr}")
        return r.stdout

    def durations(self, *args):
        return json.loads(self.run("durations", "--json", *args))


# Transcript entries
def prompt(sec, text="do the thing"):
    return {"type": "user", "timestamp": iso(sec), "message": {"role": "user", "content": text}}


def answer(sec, text="ok"):
    return {"type": "assistant", "timestamp": iso(sec), "message": {"content": [{"type": "text", "text": text}]}}


def bash(sec, tid, command):
    return {"type": "assistant", "timestamp": iso(sec),
            "message": {"content": [{"type": "tool_use", "id": tid, "name": "Bash", "input": {"command": command}}]}}


def result(sec, tid, text):
    return {"type": "user", "timestamp": iso(sec),
            "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": text}]}}


class LogTest(unittest.TestCase):
    def setUp(self):
        self.e = Env()
        self.e.state("demo", "s-demo")

    def tearDown(self):
        self.e.close()

    def test_step_logs_an_event(self):
        self.e.run("step", "demo", "0/3", "reading")
        self.e.run("step", "demo", "1/3", "building it")
        ev = self.e.logged()
        self.assertEqual([(x["event"], x["done"], x["total"], x["next"]) for x in ev],
                         [("step", 0, 3, "reading"), ("step", 1, 3, "building it")])
        self.assertEqual({x["thread"] for x in ev} | {x["session"] for x in ev} | {x["model"] for x in ev},
                         {"demo", "s-demo", "opus"})

    def test_step_moves_finished_next_items_to_the_history(self):
        st = os.path.join(self.e.threads, "demo.md")
        with open(st, "a") as f:
            f.write("\n## Now\n- Done 10:00: stays, it is under Now\n\n## Next\n- Done 10:05: wrote the parser\n"
                    "  with a second line\n- write the tests\n- [x] old item\n- ~~dropped~~\n\n## Decisions\n- none\n")
        out = self.e.run("step", "demo", "2/4", "tests")
        self.assertIn("3 finished item(s) moved", out)
        body = open(st).read()
        self.assertIn("## Next\n- write the tests\n\n## Decisions\n- none\n", body)
        self.assertIn("- Done 10:00: stays", body)
        self.assertIn("progress: 2/4 tests", body)
        hist = open(os.path.join(self.e.threads, "demo.history")).read()
        self.assertRegex(hist, r"## Moved \d{4}-\d\d-\d\d \d\d:\d\d\n- Done 10:05: wrote the parser\n  with a second line\n"
                               r"- \[x\] old item\n- ~~dropped~~\n$")
        self.assertNotIn("moved", self.e.run("step", "demo", "3/4", "more"))     # nothing left to move
        self.assertIn("(finished items: ", self.e.run("show", "demo"))
        self.e.run("rm", "demo")
        self.assertFalse(os.path.exists(os.path.join(self.e.threads, "demo.history")))

    def test_present_notifies_or_opens_now_and_logs(self):
        bin_ = os.path.join(self.e.dir, "bin")
        os.makedirs(bin_)
        calls = os.path.join(self.e.dir, "calls")
        for tool, line in (("desk", 'echo "desk $*" >> ' + calls), ("notify-send", 'echo "notify $*" >> ' + calls + "; echo open")):
            with open(os.path.join(bin_, tool), "w") as f:
                f.write("#!/bin/sh\n" + line + "\n")
            os.chmod(os.path.join(bin_, tool), 0o755)
        env = dict(self.e.env, PATH=bin_ + ":" + os.environ["PATH"], AGENTIC_THREAD="demo")
        pic = os.path.join(self.e.dir, "shot.png")
        open(pic, "w").write("png")
        run = lambda *a: subprocess.run([sys.executable, THREAD, "present", *a], capture_output=True, text=True, env=env)
        self.assertIn("Opened", run(pic, "--now").stdout)
        self.assertIn("notification", run("https://example.org/page").stdout)
        for _ in range(50):
            if os.path.exists(calls) and "open https" in open(calls).read():
                break
            time.sleep(0.1)
        c = open(calls).read()
        self.assertIn(f"desk open {pic}\n", c)
        self.assertIn("notify -a Claude --action=open=Open --wait -- 'demo' has something to show page\n", c)
        self.assertIn("desk open https://example.org/page\n", c)                 # the owner pressed Open
        self.assertEqual(run("/nope/missing.png").returncode, 1)
        ev = [x for x in self.e.logged() if x["event"] == "present"]
        self.assertEqual([(x["target"], x["now"], x["session"]) for x in ev],
                         [(pic, True, "s-demo"), ("https://example.org/page", False, "s-demo")])

    def test_signal_logs_only_for_the_stop_hook_and_keeps_its_output(self):
        self.e.run("step", "demo", "1/3", "building")
        self.assertEqual(self.e.run("signal", "demo"), "paused\t1/3\t\n")
        self.assertEqual(len(self.e.logged()), 1)               # by hand: no stop event
        tp = self.e.transcript("s-demo", [prompt(0), answer(5)])
        self.assertEqual(self.e.run("signal", "demo", "--transcript", tp), "paused\t1/3\t\n")
        self.e.run("step", "demo", "3/3", "done")
        self.assertEqual(self.e.run("signal", "demo", "--transcript", tp), "done\t3/3\t\n")
        stops = [(x["label"], x["detail"]) for x in self.e.logged() if x["event"] == "stop"]
        self.assertEqual(stops, [("paused", "1/3"), ("done", "3/3")])

    def test_sent_resets_at_a_turn_a_peer_message_started(self):
        # A SendMessage from another session that wakes the thread is stored as a meta user entry with origin
        # kind "peer"; it starts a new turn, so a SendMessage to main-chat in the turn before no longer counts.
        send = {"type": "assistant", "timestamp": iso(5), "message": {"content": [
            {"type": "tool_use", "id": "t1", "name": "SendMessage", "input": {"to": "main-chat", "message": "q"}}]}}
        peer = {"type": "user", "timestamp": iso(9), "isMeta": True,
                "origin": {"kind": "peer", "name": "main-chat"},       # from main: never a quiet handoff
                "message": {"role": "user", "content": "<cross-session-message from=\"x\">do it</cross-session-message>"}}
        tp = self.e.transcript("s-demo", [prompt(0), send, answer(6)])
        self.assertEqual(self.e.run("signal", "demo", "--transcript", tp).split("\t")[2], "sent\n")
        tp = self.e.transcript("s-demo", [prompt(0), send, answer(6), peer, answer(12)])
        self.assertEqual(self.e.run("signal", "demo", "--transcript", tp).split("\t")[2], "\n")
        meta = dict(peer, origin=None)                                     # other meta entries start no turn
        tp = self.e.transcript("s-demo", [prompt(0), send, answer(6), meta, answer(12)])
        self.assertEqual(self.e.run("signal", "demo", "--transcript", tp).split("\t")[2], "sent\n")

    def test_while_the_owner_talks_to_a_thread_no_stop_tells_the_main_chat(self):
        # 2026-12-15: a tutoring thread sent [done] on every answer while the owner typed in its window.
        # 2026-12-17: a security thread sent [needs] and "still open" lines the owner had just read there.
        self.e.env["THREAD_AWAY"] = ""                                      # not away, whatever this screen shows
        now = time.time() - T0
        typed = lambda sec, text="why 0,84": dict(prompt(sec, text), origin={"kind": "human"}, promptSource="typed")
        sent = lambda tp: self.e.run("signal", "demo", "--transcript", tp).split("\t")[2].strip()
        self.e.run("step", "demo", "3/3", "done")
        tp = self.e.transcript("s-demo", [typed(now - 120), answer(now - 100)])
        self.assertEqual(sent(tp), "owner")
        self.e.run("step", "demo", "1/3", "building")                       # a pause too
        self.assertEqual(sent(tp), "owner")
        self.e.run("needs", "demo", "log in to the site")                   # and a needs
        self.assertEqual(self.e.run("signal", "demo", "--transcript", tp).split("\t")[0], "needs")
        self.assertEqual(sent(tp), "owner")
        # The owner typed 10 min ago, the main chat relayed something since: still talking.
        tp = self.e.transcript("s-demo", [typed(now - 600), answer(now - 590),
                                          typed(now - 60, "Owner, word for word: go on"), answer(now - 50)])
        self.assertEqual(sent(tp), "owner")
        tp = self.e.transcript("s-demo", [typed(now - 960), answer(now - 100)])    # typed 16 min ago: gone
        self.assertEqual(sent(tp), "")
        tp = self.e.transcript("s-demo", [typed(now - 120, "Owner, word for word: go on"), answer(now - 100)])
        self.assertEqual(sent(tp), "")                                      # only the main chat's relay
        self.e.state("other", "s-other")
        for text in ("From the main chat: go on", "other: go on", "From another Claude session: go on"):
            tp = self.e.transcript("s-demo", [typed(now - 120, text), answer(now - 100)])
            self.assertEqual(sent(tp), "")                                  # `thread send` put the sender in front
        tp = self.e.transcript("s-demo", [typed(now - 120, "colour: go on"), answer(now - 100)])
        self.assertEqual(sent(tp), "owner")                                 # no thread of that name
        tp = self.e.transcript("s-demo", [prompt(now - 120), answer(now - 100)])
        self.assertEqual(sent(tp), "")                                      # not marked as typed by a person
        tp = self.e.transcript("s-demo", [typed(now - 120), answer(now - 100)])
        self.e.env["THREAD_AWAY"] = "the screen is locked"                  # locked: they left
        self.assertEqual(sent(tp), "")

    def test_a_prompt_code_typed_is_not_the_owners(self):
        self.e.env["THREAD_AWAY"] = ""
        now = time.time() - T0
        typed = dict(prompt(now - 60, "go on with step 2"), origin={"kind": "human"}, promptSource="typed")
        tp = self.e.transcript("s-demo", [typed, answer(now - 50)])
        self.e.run("step", "demo", "3/3", "done")
        self.assertEqual(self.e.run("signal", "demo", "--transcript", tp).split("\t")[2].strip(), "owner")
        os.makedirs(os.path.join(self.e.dir, "state", "agentic", "typed"))
        with open(os.path.join(self.e.dir, "state", "agentic", "typed", "demo.json"), "w") as f:
            json.dump([T0 + now - 61], f)                                   # `thread send` typed it
        self.assertEqual(self.e.run("signal", "demo", "--transcript", tp).split("\t")[2].strip(), "")
        os.remove(os.path.join(self.e.dir, "state", "agentic", "typed", "demo.json"))
        self.e.events([{"ts": now - 70, "thread": "demo", "event": "resume"}])  # `thread resume` typed its brief
        self.assertEqual(self.e.run("signal", "demo", "--transcript", tp).split("\t")[2].strip(), "")

    def test_a_paused_or_idle_stop_that_answered_another_thread_is_a_quiet_handoff(self):
        def peer(sec, who):
            o = {"kind": "peer", "name": who} if who else {"kind": "peer"}
            return {"type": "user", "timestamp": iso(sec), "isMeta": True, "origin": o,
                    "message": {"role": "user", "content": "<cross-session-message>go on</cross-session-message>"}}
        def tool(sec, name, inp):
            return {"type": "assistant", "timestamp": iso(sec), "message": {"content": [
                {"type": "tool_use", "id": f"t{sec}", "name": name, "input": inp}]}}
        reply = lambda sec, to="other-thread": tool(sec, "SendMessage", {"to": to, "message": "done, see x"})
        sig = lambda entries, n="demo": self.e.run("signal", n, "--transcript", self.e.transcript("s-" + n, entries))
        self.e.run("step", "demo", "1/3", "building")
        self.assertEqual(sig([prompt(0), answer(2), peer(5, "other-thread"), reply(7), answer(8)]),
                         "paused\t1/3\tpeer\n")                              # answered its sender: no inbox line
        self.assertEqual(sig([peer(5, "other-thread"), reply(7, "other-thread [3fa9c1]"), answer(8)]),
                         "paused\t1/3\tpeer\n")
        # Goes out as before: answered nobody (stalled), answered someone else, touched needs, came from the main
        # chat, had no sender name, or a typed prompt came after it.
        self.assertEqual(sig([peer(5, "other-thread"), answer(8)]), "paused\t1/3\t\n")
        self.assertEqual(sig([peer(5, "other-thread"), reply(7, "third"), answer(8)]), "paused\t1/3\t\n")
        self.assertEqual(sig([peer(5, "other-thread"), tool(6, "Bash", {"command": "thread needs --clear"}),
                              reply(7), answer(8)]), "paused\t1/3\t\n")
        self.assertEqual(sig([peer(5, "main-chat"), reply(7, "main-chat"), answer(8)]), "paused\t1/3\tsent\n")
        self.assertEqual(sig([peer(5, ""), reply(7, "?"), answer(8)]), "paused\t1/3\t\n")
        self.assertEqual(sig([peer(0, "other-thread"), reply(1), prompt(5), answer(8)]), "paused\t1/3\t\n")
        # Sessions reply to the uds: address in from=, which the transcript maps to the sender's name.
        def peer_at(sec, who, addr):
            e = peer(sec, who)
            e["origin"]["from"] = addr
            return e
        def queued(sec, text):
            return {"type": "attachment", "timestamp": iso(sec),
                    "attachment": {"type": "queued_command", "prompt": text}}
        msg = lambda addr, who: f'<cross-session-message from="{addr}" from-name="{who}">x</cross-session-message>'
        A, M = "uds:/run/user/1000/cc-socks/11.sock", "uds:/run/user/1000/cc-socks/22.sock"
        main_before = [peer_at(0, "main-chat", M), answer(1)]
        self.assertEqual(sig([peer_at(5, "other-thread", A), reply(7, A), answer(8)]), "paused\t1/3\tpeer\n")
        self.assertEqual(sig(main_before + [prompt(3), reply(4, M), answer(5)]), "paused\t1/3\tsent\n")
        self.assertEqual(sig([queued(3, msg(M, "main-chat")), prompt(4), reply(5, M), answer(6)]),
                         "paused\t1/3\tsent\n")                              # address learnt from a queued one
        # Anyone else speaking during the turn (main-chat, a typed line, a third session) keeps the stop loud;
        # more from the same sender and background notifications don't.
        start = [peer_at(5, "other-thread", A)]
        self.assertEqual(sig(start + [queued(6, msg(M, "main-chat")), reply(7, A), answer(8)]), "paused\t1/3\t\n")
        self.assertEqual(sig(start + [queued(6, "Answers from the owner: yes"), reply(7, A), answer(8)]),
                         "paused\t1/3\t\n")
        self.assertEqual(sig(start + [queued(6, msg("uds:x", "third")), reply(7, A), answer(8)]), "paused\t1/3\t\n")
        self.assertEqual(sig(start + [queued(6, msg(A, "other-thread")), queued(6, "<task-notification>x"),
                                      reply(7, A), answer(8)]), "paused\t1/3\tpeer\n")
        self.e.state("misc", "s-misc")
        self.assertEqual(sig([peer(5, "other-thread"), reply(7), answer(8)], "misc"), "idle\t\tpeer\n")
        # done and needs concern the owner: they go out as before, handoff or not.
        handoff = [peer(5, "other-thread"), reply(7), answer(8)]
        self.e.run("step", "demo", "3/3", "done")
        self.assertEqual(sig(handoff), "done\t3/3\t\n")
        self.e.run("step", "demo", "2/3", "waiting")
        env = dict(self.e.env, AGENTIC_THREAD="demo")
        subprocess.run([sys.executable, THREAD, "needs", "run the script"], env=env, capture_output=True)
        self.assertEqual(sig(handoff), "needs\trun the script\t\n")

    def test_misc_between_jobs_is_idle_not_paused(self):
        self.e.state("misc", "s-misc")
        self.assertEqual(self.e.run("signal", "misc"), "idle\t\t\n")           # no steps yet
        self.e.run("step", "misc", "0/1", "waiting for the first job")
        self.assertEqual(self.e.run("signal", "misc"), "idle\t\t\n")
        self.e.run("step", "misc", "2/5", "testing")
        self.assertEqual(self.e.run("signal", "misc"), "paused\t2/5\t\n")      # stopped mid-job: a pause
        self.e.run("step", "misc", "5/5", "done")
        self.assertEqual(self.e.run("signal", "misc"), "done\t5/5\t\n")
        self.e.run("step", "demo", "0/3", "reading")
        self.assertEqual(self.e.run("signal", "demo"), "paused\t0/3\t\n")      # other threads unchanged

    def test_unwritable_log_never_breaks_a_step(self):
        os.makedirs(self.e.log)                                   # a folder where the file should be
        self.assertIn("demo: 1/3", self.e.run("step", "demo", "1/3"))


class WatchBase(unittest.TestCase):
    """`thread watch` with tmux, `claude agents` and `inbox` replaced by stubs in the throwaway home."""

    def setUp(self):
        self.e = Env()
        self.bin = os.path.join(self.e.dir, "stubbin")
        local = os.path.join(self.e.dir, ".local", "bin")
        os.makedirs(self.bin)
        os.makedirs(local)
        self.agents = os.path.join(self.e.dir, "agents.json")
        self.added = os.path.join(self.e.dir, "inbox-added")
        self.wins = os.path.join(self.e.dir, "windows")
        stubs = {
            # capture-pane -p -t %<n>: the screen file of pane n if the test wrote one, else a still screen
            # list-windows with #{@asking} (the gold tabs): the windows.asking file; set-option is logged
            os.path.join(self.bin, "tmux"): f'case "$*" in *@asking*) [ "$1" = list-windows ] && '
                                            f'cat {self.wins}.asking 2>/dev/null; [ "$1" = set-option ] && '
                                            f'echo "$*" >> {self.wins}.set; exit 0;; esac\n'
                                            f'[ "$1" = list-windows ] && cat {self.wins}\n'
                                            f'[ "$1" = list-clients ] && cat {self.wins}.clients 2>/dev/null\n'
                                            f'[ "$1" = capture-pane ] && screen={self.e.dir}/screen-"${{4#%}}" && '
                                            'if [ -f "$screen" ]; then cat "$screen"; else echo "nothing happens"; fi\n'
                                            'exit 0',
            os.path.join(local, "claude"): f"cat {self.agents}",
            os.path.join(local, "inbox"): f'echo "$*" >> {self.added}',
            os.path.join(local, "desk"): f'echo "$*" >> {self.added}.desk',
            # the API answers, the router and 1.1.1.1 do (files api-down, router-down, inet-down), no journal
            os.path.join(self.bin, "curl"): f'[ -f {self.e.dir}/api-down ] && {{ printf 000; exit 7; }}; printf 200',
            os.path.join(self.bin, "ping"): f'case "$*" in *1.1.1.1) [ ! -f {self.e.dir}/inet-down ];; '
                                            f'*) [ ! -f {self.e.dir}/router-down ];; esac',
            os.path.join(self.bin, "ip"): 'echo "default via 192.0.2.1 dev demo0"',
            os.path.join(self.bin, "journalctl"): f'cat {self.e.dir}/journal 2>/dev/null',
        }
        self.e.env["THREAD_CUT_TIMES"] = "0,0,0,0"
        for path, body in stubs.items():
            with open(path, "w") as f:
                f.write("#!/bin/sh\n" + body + "\n")
            os.chmod(path, 0o755)
        self.e.env["PATH"] = self.bin + os.pathsep + self.e.env["PATH"]

    def tearDown(self):
        self.e.close()

    def threads(self, rows):
        """rows: (name, progress, claude state); every one has its own tmux window."""
        with open(self.wins, "w") as f:
            f.writelines(f"{n}\t{i + 2}\t{100 + i}\t%{i}\t0\n" for i, (n, _, _) in enumerate(rows))
        with open(self.agents, "w") as f:
            json.dump([{"sessionId": "s-" + n, "state": st} for n, _, st in rows], f)
        for n, prog, _ in rows:
            self.e.state(n, "s-" + n, progress=prog)

    def stalled_after_ten_minutes(self):
        self.e.run("watch")
        watch = os.path.join(self.e.dir, "state", "agentic", "watch")
        for f in os.listdir(watch):                                  # pretend the screens stayed 11 min
            with open(os.path.join(watch, f)) as fh:
                w = json.load(fh)
            if "fp_at" in w:
                w["fp_at"] -= 660
            with open(os.path.join(watch, f), "w") as fh:
                json.dump(w, fh)
        self.e.run("watch")
        try:
            with open(self.added) as fh:
                return sorted(l.split("'")[1] for l in fh)
        except OSError:
            return []


class CutTest(WatchBase):
    """An internet outage (2026-12-18): turns that ended on a lost connection go on by themselves."""
    LOST = "API Error: Connection dropped (ECONNRESET). A VPN, firewall, or security software can cause this."
    FOOT = ("─" * 40, "❯ ", "─" * 40, "  Opus 5.5 · context 7%")

    def setUp(self):
        super().setUp()
        self.keys = os.path.join(self.e.dir, "keys")
        tmux = os.path.join(self.bin, "tmux")
        body = open(tmux).read().replace("#!/bin/sh\n", f'#!/bin/sh\n[ "$1" = send-keys ] && echo "$3 $*" >> {self.keys}\n'
                                       f'[ "$3" = -e ] && {{ cat "{self.e.dir}/screen-${{5#%}}"; exit; }}\n', 1)
        with open(tmux, "w") as f:
            f.write(body)
        self.statedir = os.path.join(self.e.dir, "state", "agentic")
        os.makedirs(os.path.join(self.statedir, "progress"), exist_ok=True)

    def err(self, ago, text=LOST, error="server_error"):
        at = datetime.fromtimestamp(time.time() - ago).astimezone().isoformat()
        return {"type": "assistant", "uuid": f"e{ago}", "timestamp": at, "isApiErrorMessage": True, "error": error,
                "message": {"content": [{"type": "text", "text": text}]}}

    def cut(self, names, ago=300, **kw):
        """Threads (and "main", which has no state file) whose turn ended on an error `ago` seconds ago."""
        self.threads([(n, "1/3 x", "idle") for n in names if n != "main"])
        if "main" in names:
            with open(self.wins, "a") as f:
                f.write("main\t1\t990\t%9\t0\n")
            ag = json.load(open(self.agents))
            with open(self.agents, "w") as f:
                json.dump(ag + [{"sessionId": "s-main", "pid": 990, "status": "idle", "name": "main-chat"}], f)
        panes = [n for n in names if n != "main"]
        for n in names:
            self.screen(9 if n == "main" else panes.index(n), "  ⎿  API Error", *self.FOOT)
            self.e.transcript("s-" + n, [dict(prompt(0), uuid="p0"), self.err(ago, **kw)])
            if n != "main":
                with open(os.path.join(self.statedir, "progress", n + ".json"), "w") as f:
                    json.dump({"name": n, "state": "working", "at": int(time.time()) - ago}, f)

    def screen(self, i, *lines):
        with open(os.path.join(self.e.dir, f"screen-{i}"), "w") as f:
            f.write("\n".join(lines) + "\n")

    def read(self, path):
        try:
            return open(path).read().splitlines()
        except OSError:
            return []

    def sent(self):
        """Panes that got a message, in order."""
        return [l.split()[0] for l in self.read(self.keys) if l.endswith(" Enter")]

    def lines(self):
        return self.read(self.added)

    def desk(self):
        return self.read(self.added + ".desk")

    def flag(self, name, on=True):
        p = os.path.join(self.e.dir, name)
        open(p, "w").close() if on else os.remove(p)

    def record(self, name="a", **change):
        p = os.path.join(self.statedir, "cut.json")
        d = json.load(open(p))
        d["sessions"][name].update(change)
        with open(p, "w") as f:
            json.dump(d, f)

    def log(self):
        return self.read(os.path.join(self.statedir, "outages.log"))

    def net(self):
        return json.loads(self.e.run("outages", "--json"))

    def test_the_main_chat_and_threads_go_on_by_themselves(self):
        self.cut(["b", "a", "main"])
        self.e.run("watch")
        self.assertEqual(self.sent(), ["%9", "%0", "%1"])                   # the main chat first
        typed = [l for l in self.read(self.keys) if " -l " in l]
        self.assertIn("Automatic message (thread watch): the connection to the API was lost at ", typed[0])
        self.assertIn("check that your last step is complete", typed[1])
        self.assertEqual((self.lines(), self.desk()), ([], []))             # nobody is told
        p = json.load(open(os.path.join(self.statedir, "progress", "a.json")))
        self.assertEqual((p["state"], p["signal"]), ("stuck", "connection"))
        self.assertIn("continued after a lost connection: main, ", self.log()[-1])
        self.e.run("watch")
        self.assertEqual(len(self.sent()), 3)                               # the next try waits

    def test_only_lost_connections_and_server_faults_count(self):
        sys.path.insert(0, os.path.dirname(THREAD))
        for text, error, lost in (
                (self.LOST, "server_error", True),
                ("API Error: Connection lost mid-response. The response above may be incomplete.", "server_error", True),
                ("API Error: Can't reach the API server — check your internet or DNS (ENOTFOUND)", "unknown", True),
                ("API Error: Request timed out. Check your internet connection and proxy settings", "unknown", True),
                ("API Error: 500 Internal server error. This is a server-side issue", "server_error", True),
                ("API Error: Repeated 529 Overloaded errors. The API is at capacity", "server_error", True),
                ("API Error: Opus's safeguards flagged this message.", "invalid_request", False),
                ("API Error: Opus's safeguards flagged this message.", "server_error", False),
                ("Login reached its time limit · Please run /login", "authentication_failed", False),
                ("Unable to connect to API: SSL certificate verification failed", "unknown", False),
                ("You've hit your session limit · resets 4pm", "rate_limit", False),
                ("Credit balance is too low", "billing_error", False),
                ("API Error: something new", "server_error", False)):
            with self.subTest(text=text):
                self.cut(["a"], text=text, error=error)
                if os.path.exists(self.keys):
                    os.remove(self.keys)
                if os.path.exists(os.path.join(self.statedir, "cut.json")):
                    os.remove(os.path.join(self.statedir, "cut.json"))
                self.e.run("watch")
                self.assertEqual(bool(self.sent()), lost)

    def test_a_cut_thread_with_an_open_round_goes_on_only_if_it_had_new_work(self):
        tool = {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {}}]}}
        for later, sent in (([], []), ([dict(prompt(0, "another thread's report"), origin={"kind": "peer"})], ["%0"]),
                            ([tool], ["%0"])):                     # it carried on in the turn that asked
            with self.subTest(later=later):
                for p in (self.keys, os.path.join(self.statedir, "cut.json")):
                    if os.path.exists(p):
                        os.remove(p)
                self.cut(["a"])
                tp = os.path.join(self.e.projects, "s-a.jsonl")
                entries = [json.loads(l) for l in open(tp)]
                for e in later:
                    e["timestamp"] = datetime.fromtimestamp(time.time() - 400).astimezone().isoformat()
                self.e.transcript("s-a", entries[:1] + later + entries[1:])      # the report, then the cut
                asked = datetime.fromtimestamp(time.time() - 3600).isoformat(timespec="seconds")
                with open(os.path.join(self.e.threads, "a.questions.json"), "w") as f:
                    json.dump({"thread": "a", "round": "r1", "asked": asked if later else
                               datetime.now().isoformat(timespec="seconds"), "questions": ROUND["questions"]}, f)
                self.e.run("watch")
                self.assertEqual(self.sent(), sent)

    def test_nothing_is_sent_while_the_api_is_away(self):
        self.cut(["a"])
        self.flag("api-down"), self.flag("inet-down")
        self.e.run("watch")
        self.assertEqual((self.sent(), self.lines()), ([], []))
        n = self.net()
        self.assertTrue(n["outage"])
        self.assertEqual(list(n["cut"]), ["a"])
        p = os.path.join(self.statedir, "cut.json")                         # it began 9 min ago
        d = json.load(open(p))
        d["outage"]["start"] -= 540
        with open(p, "w") as f:
            json.dump(d, f)
        self.flag("api-down", False)
        self.e.run("watch")
        self.assertEqual(self.sent(), ["%0"])
        self.assertRegex(self.log()[0], r"\(9 min \d+ s\) no internet; router answers: yes; internet by IP: no$")
        self.assertIsNone(self.net()["outage"])
        self.assertIn("continued after a lost connection: a", self.e.run("outages"))

    def test_it_waits_until_the_api_answers_steadily(self):
        self.cut(["a"])
        curl = os.path.join(self.bin, "curl")                               # answers, misses once, answers
        with open(curl, "w") as f:
            f.write(f'#!/bin/sh\necho x >> {self.e.dir}/n; [ "$(wc -l < {self.e.dir}/n)" = 2 ] && exit 7; printf 200\n')
        self.e.env["THREAD_CUT_TIMES"] = "0.6,0.2,0,9"
        self.e.run("watch")
        self.assertEqual(self.sent(), ["%0"])
        self.assertGreaterEqual(len(self.read(os.path.join(self.e.dir, "n"))), 5)   # the minute began again
        self.assertEqual(len([l for l in self.log() if " to " in l]), 0)    # a blip is no outage

    def test_who_is_left_alone(self):
        names = ["esc", "dialog", "draft", "asked", "paused", "capped", "bare", "gone"]
        self.cut(names)
        with open(os.path.join(self.e.projects, "s-esc.jsonl"), "a") as f:
            f.write(json.dumps(dict(prompt(99, "[Request interrupted by user]"), uuid="u9")) + "\n")
        self.screen(1, "  Do you want to proceed?", "  ❯ 1. Yes", "    2. No", "  Esc to cancel")
        self.screen(2, "  ⎿  API Error", "─" * 40, "❯ a half typed line", "─" * 40, "  Opus 5.5")
        with open(os.path.join(self.e.threads, "asked.questions.json"), "w") as f:
            json.dump({"thread": "asked", "round": "r1", "asked": datetime.now().isoformat(timespec="seconds"),
                       "questions": ROUND["questions"]}, f)
        self.e.state("bare", "s-bare", origin="bare")
        ag = [a for a in json.load(open(self.agents)) if a["sessionId"] != "s-gone"]
        with open(self.agents, "w") as f:
            json.dump(ag, f)
        now = int(time.time())
        with open(os.path.join(self.statedir, "usage.log"), "w") as f:
            f.write(f"{now} 10 {now + 9000} 13 {now + 400000}\n")
        self.e.run("budget", "stop", "10", "--only", "capped")
        told = os.path.join(self.statedir, "budget-told.json")
        d = json.load(open(told))
        next(iter(d["caps"].values()))["paused"] = {"paused": now + 9000}
        with open(told, "w") as f:
            json.dump(d, f)
        self.e.run("watch")
        self.assertEqual(self.sent(), [])
        self.assertEqual(self.net()["cut"], {})                             # night needn't wait for them
        self.assertEqual([l for l in self.lines() if "stuck" in l], [])
        self.record("draft", blocked_at=time.time() - 1000)
        self.e.run("watch")
        self.e.run("watch")
        self.assertEqual(len([l for l in self.lines() if "'draft' stuck" in l and "typed text" in l]), 1)
        self.screen(2, "  ⎿  API Error", *self.FOOT)                        # the draft is gone
        self.e.run("watch")
        self.assertEqual(self.sent(), ["%2"])

    def test_tries_grow_apart_and_the_main_chat_hears_it_once_at_the_end(self):
        self.cut(["a"], ago=1200)
        for n in range(1, 6):
            self.e.run("watch")
            self.assertEqual(len(self.sent()), n)
            d = json.load(open(os.path.join(self.statedir, "cut.json")))["sessions"]["a"]
            self.assertEqual(round(d["next"] - d["sent"]), (120, 300, 900, 1800, 3600)[n - 1])
            self.assertEqual(self.lines(), [])
            self.e.transcript("s-a", [dict(prompt(0), uuid="p0"), self.err(1000 - n)])      # it dies again
            self.record(next=0 if n < 5 else time.time() + 3600, sent=time.time() - 100)
        self.e.run("watch")
        self.e.run("watch")
        self.assertEqual(len(self.sent()), 5)
        self.assertEqual(len(self.lines()), 1)
        self.assertIn("add --wake stuck thread 'a' stuck: its turn stopped on a lost connection at", self.lines()[0])
        self.assertIn("5 tries to continue it failed", self.lines()[0])
        self.record(next=0)                                                 # one try an hour goes on
        self.e.run("watch")
        self.assertEqual((len(self.sent()), len(self.lines())), (6, 1))
        self.record(next=0, first=time.time() - 13 * 3600)                  # not forever
        self.e.run("watch")
        self.assertEqual(len(self.sent()), 6)

    def test_after_it_worked_for_a_while_the_count_starts_again(self):
        self.cut(["a"])
        self.e.run("watch")
        self.e.transcript("s-a", [dict(prompt(0), uuid="p0"), dict(answer(60), uuid="a1")])
        self.e.run("watch")
        self.assertEqual(self.net()["cut"], {})
        self.record(ok=time.time() - 1000)
        self.e.run("watch")
        self.assertEqual(json.load(open(os.path.join(self.statedir, "cut.json")))["sessions"], {})

    def test_the_main_chat_and_silent_threads_fail_to_the_owner(self):
        os.makedirs(os.path.join(self.e.dir, "data", "agentic", "profiles"))
        self.cut(["main", "quiet"])
        path = os.path.join(self.e.threads, "quiet.md")
        text = open(path).read().replace("status: running\n", "status: running\nreport: none\n", 1)
        with open(path, "w") as f:
            f.write(text)
        self.e.run("watch")
        self.assertEqual(len(self.sent()), 2)
        for n in ("main", "quiet"):
            self.record(n, tries=5, sent=time.time() - 100, next=time.time() + 999)
        self.e.run("watch")
        self.assertEqual(self.lines(), [])
        self.assertEqual(len(self.desk()), 2)
        self.assertIn("notify The main chat stopped on a lost connection", self.desk()[0])

    def test_an_error_from_long_ago_is_only_told(self):
        self.cut(["a"], ago=3 * 3600)
        self.e.run("watch")
        self.e.run("watch")
        self.assertEqual(self.sent(), [])
        self.assertEqual(len(self.lines()), 1)
        self.assertIn("'a' stuck: its turn stopped on an API error at", self.lines()[0])

    def test_networkmanager_gives_the_exact_times_also_between_two_runs(self):
        t = time.time() - 3600
        nm = "demo NetworkManager[1]: <info>  [1.2] "
        with open(os.path.join(self.e.dir, "journal"), "w") as f:
            f.write("".join(f"{t + s:.6f} {nm}{text}\n" for s, text in (
                (0, "manager: NetworkManager state is now CONNECTED_SITE"),
                (514, "manager: NetworkManager state is now CONNECTED_GLOBAL"),
                (1000, "manager: sleep: sleep requested (sleeping: no  enabled: yes)"),     # a suspend is no outage
                (1000.1, "manager: NetworkManager state is now DISABLED (ASLEEP)"),
                (1700, "manager: sleep: wake requested (sleeping: yes  enabled: yes)"),     # nor what follows it
                (1700.1, "manager: NetworkManager state is now CONNECTED_GLOBAL"),
                (1700.2, "manager: NetworkManager state is now CONNECTED_LOCAL"),
                (1703, "manager: NetworkManager state is now CONNECTING"),
                (1735, "manager: NetworkManager state is now CONNECTED_LOCAL"),
                (1742, "manager: NetworkManager state is now CONNECTED_GLOBAL"),
                (2000, "manager: NetworkManager state is now CONNECTED_SITE"),
                (2002, "manager: NetworkManager state is now CONNECTED_GLOBAL"),
                (2100, "caught SIGTERM, shutting down normally."),                          # a reboot
                (2100.1, "manager: NetworkManager state is now CONNECTED_SITE"),
                (2300, "NetworkManager (version 1.0) is starting... (boot:demo)"),
                (2303, "manager: NetworkManager state is now CONNECTING"),
                (2337, "manager: NetworkManager state is now CONNECTED_SITE"),
                (2338, "manager: NetworkManager state is now CONNECTED_GLOBAL"))))
        self.threads([])
        self.e.run("watch")
        self.e.run("watch")
        log = self.log()
        self.assertEqual(len(log), 2, log)
        self.assertIn("(8 min 34 s) no internet; router answers: not checked; internet by IP: not checked; "
                      "NetworkManager: CONNECTED_SITE (this PC's link was up)", log[0])
        self.assertIn("(0 min 2 s)", log[1])

    def test_a_session_that_still_retries_is_not_quiet(self):
        self.threads([("a", "1/3 x", "busy")])
        self.screen(0, "✻ Working… (12m 3s)", "  ⎿  API error · Retrying in 30s · attempt 7/15", "─" * 40, "❯ ", "─" * 40,
                    "  esc to interrupt")
        self.assertEqual(self.stalled_after_ten_minutes(), [])


class CardTest(WatchBase):
    """`thread card`: which stops of the main chat give the owner a desktop card (2026-12-18)."""
    END = {"type": "system", "subtype": "turn_duration"}

    def setUp(self):
        super().setUp()
        self.e.state("demo", "s-demo", progress="2/3 wait")

    @staticmethod
    def said(text, **fields):
        return dict({"type": "user", "message": {"role": "user", "content": text}, "origin": {"kind": "human"},
                     "promptSource": "typed"}, **fields)

    def wake(self, level, text="'demo': a step", source="thread"):
        return self.said(f"[inbox, from code] Fri 12:12 [{level}] {source}: {text}")

    @staticmethod
    def peer(name="demo", text="a step"):
        return {"type": "user", "isMeta": True, "message": {"role": "user", "content": text},
                "origin": {"kind": "peer", "name": name, "from": "uds:" + name}}

    @staticmethod
    def queued(text, kind="human"):
        return {"type": "attachment", "attachment": {"type": "queued_command", "prompt": text, "origin": {"kind": kind}}}

    @staticmethod
    def hooked(line):
        return {"type": "attachment", "attachment": {"type": "hook_success", "hookEvent": "UserPromptSubmit",
                                                     "content": "Inbox:\n- " + line}}

    @staticmethod
    def sent(to):
        return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "SendMessage",
                                                              "input": {"to": to, "message": "x"}}]}}

    def card(self, *entries, reply="demo: 2 of 3, nothing for you to do.", record=False):
        path = self.e.transcript("s-main", [self.said("hi"), self.END, *entries])
        return self.e.run("card", "--transcript", path, "--answer", reply, *(["--record"] if record else [])) \
            .rstrip("\n").split("\t")

    def test_pauses_and_infos_are_quiet(self):
        for e in (self.wake("paused 5/8"), self.wake("paused"), self.wake("info", "pulled", "insync"), self.peer()):
            self.assertEqual(self.card(e)[0], "quiet", e)

    def test_what_is_never_lost(self):
        for level in ("needs", "questions", "done", "stuck", "stalled", "hung", "broke", "idle", "session", "some-new-level"):
            self.assertEqual(self.card(self.wake(level))[0], "notify", level)
        for e in (self.said("why?"), self.said("from the phone", promptSource="remote"), self.said("[voice] why?"),
                  self.said("x", origin={"kind": "task-notification"}), self.said("x", origin=None),
                  self.said("[inbox, from code] can't be read"), self.peer(name=""),
                  self.wake("info", "07:20 the plan", "owner-plan"), self.wake("info", "the takeover failed", "laptop")):
            self.assertEqual(self.card(e)[0], "notify", e)
        self.assertEqual(self.card()[0], "notify")                          # nothing says what started it

    def test_a_turn_continued_after_an_outage_counts_as_what_started_it(self):
        carry = self.said("Automatic message (thread watch): the connection to the API was lost at 12:12")
        self.assertEqual(self.card(self.wake("paused 5/8"), carry)[0], "quiet")
        self.assertEqual(self.card(self.said("why?"), carry)[1], "the owner wrote")

    def test_anything_loud_in_a_quiet_turn_counts(self):
        quiet = self.wake("paused 5/8")
        self.assertEqual(self.card(quiet, self.queued("and the sofa?"))[0], "notify")
        self.assertEqual(self.card(self.said("and the sofa?"), quiet)[0], "notify")
        out = self.card(quiet, self.hooked("Fri 12:11 [needs] thread: 'a': needs: a key"))
        self.assertEqual((out[0], out[2]), ("notify", "'a': needs: a key"))
        self.assertEqual(self.card(quiet, self.hooked("Fri 12:11 [paused 1/2] thread: 'a': x"))[0], "quiet")

    def test_an_answer_that_asks_or_hands_over_notifies(self):
        for text in ("demo: ready.\n\nShall I land it?", "demo: ready. Your turn: pick the tile.", "demo is waiting for you."):
            self.assertEqual(self.card(self.wake("paused 5/8"), reply=text)[0], "notify", text)
        for text in ("demo: working. Your turn: nothing new.", "Nothing is waiting for you.", "demo: working.\n\nLanded."):
            self.assertEqual(self.card(self.wake("paused 5/8"), reply=text)[0], "quiet", text)

    def test_a_message_counts_by_what_its_sender_has_for_the_owner(self):
        self.e.run("needs", "demo", "a key")
        self.assertEqual(self.card(self.peer(), record=True)[0], "notify")
        self.assertEqual(self.card(self.peer(), record=True)[0], "quiet")    # the same needs: told
        self.e.run("needs", "demo", "another key")
        self.assertEqual(self.card(self.peer(), record=True)[0], "notify")
        self.e.state("demo", "s-demo", progress="3/3 all done")
        self.assertEqual(self.card(self.peer(), record=True)[0], "notify")
        self.assertEqual(self.card(self.peer(), record=True)[0], "quiet")

    def test_the_first_message_back_after_the_owner_asked(self):
        asked = [self.said("ask demo for the plan"), self.sent("demo"), self.END]
        self.assertEqual(self.card(*asked, self.peer())[0], "notify")
        self.assertEqual(self.card(*asked, self.peer(), self.END, self.peer())[0], "quiet")

class LeadWaitsTest(WatchBase):
    """A fake lead and its thread through the real `thread watch` and the real `lead waits`."""

    def setUp(self):
        super().setUp()
        self.e.env["PATH"] = self.bin + ":/usr/bin:/bin"                      # what a systemd timer has
        local = os.path.join(self.e.dir, ".local", "bin")
        os.symlink(THREAD, os.path.join(local, "thread"))
        self.lead = os.environ.get("LEAD_BIN") or os.path.join(os.path.dirname(THREAD), "lead")
        os.symlink(self.lead, os.path.join(local, "lead"))
        repo = os.path.join(self.e.dir, "repo")
        subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True, env=self.e.env)
        subprocess.run(["git", "-C", repo, "-c", "user.name=T", "-c", "user.email=t@example.org", "commit", "-q",
                        "--allow-empty", "-m", "start"], check=True, env=self.e.env)
        self.e.env["PATH"] += ":" + local
        r = subprocess.run([self.lead, "init", "demo", repo], capture_output=True, text=True, env=self.e.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.e.env["PATH"] = self.bin + ":/usr/bin:/bin"
        self.repo = repo

    def project(self, ui, ago, ui_ago=0):
        """demo-lead idle after a pause `ago` minutes ago; demo-ui in claude state `ui`, its last change `ui_ago`."""
        self.threads([("demo-lead", "3/8 the threads' work", "idle"), ("demo-ui", "1/2 build", ui)])
        os.makedirs(os.path.join(self.e.dir, "state", "agentic", "progress"), exist_ok=True)
        for n, st, at in (("demo-lead", "idle", ago), ("demo-ui", "working" if ui == "working" else "idle", ui_ago)):
            f = os.path.join(self.e.threads, n + ".md")
            t = open(f).read().replace("folder: /tmp", "folder: " + self.repo)
            open(f, "w").write(t)
            with open(os.path.join(self.e.dir, "state", "agentic", "progress", n + ".json"), "w") as fh:
                json.dump({"name": n, "state": st, "signal": "paused 3/8" if st == "idle" else None,
                           "detail": "waits for the last two fixes", "at": time.time() - at * 60}, fh)

    def stuck(self):
        try:
            return [l for l in open(self.added).read().splitlines() if "stuck lead" in l]
        except OSError:
            return []

    def test_the_main_chat_hears_once_about_a_lead_that_waits_too_long(self):
        self.project("working", 60)
        self.e.run("watch")
        self.assertEqual(self.stuck(), [])
        self.project("working", 95)
        self.e.run("watch")
        self.e.run("watch")
        self.assertEqual(self.stuck(), ["add --wake stuck lead 'demo-lead' has waited 95 min while demo-ui works; its "
                                        "last words: waits for the last two fixes"])

    def test_a_lead_left_alone(self):
        self.project("idle", 50, 35)
        self.e.run("watch")
        self.assertIn("has waited 50 min and none of its threads works any more", self.stuck()[0])

class HeldTest(WatchBase):
    """Lines held while the owner talked to a thread: one line of what is still open once they left."""

    def setUp(self):
        super().setUp()
        self.e.env["THREAD_AWAY"] = ""
        self.now = time.time() - T0
        self.e.state("demo", "s-demo", progress="2/3 waiting")

    def talk(self, ago):
        typed = dict(prompt(self.now - ago, "and now?"), origin={"kind": "human"}, promptSource="typed")
        self.e.transcript("s-demo", [typed, answer(self.now - ago + 10)])

    def lines(self):
        try:
            return open(self.added).read().splitlines()
        except OSError:
            return []

    def test_a_held_needs_goes_out_once_after_the_owner_left(self):
        self.e.run("needs", "demo", "replace the recovery code")
        self.talk(120)
        self.assertEqual(subprocess.run([sys.executable, THREAD, "talking", "demo", "--hold", "needs"],
                                        env=self.e.env).returncode, 0)
        self.e.run("hold", "demo", "needs")
        self.e.run("watch")
        self.assertEqual(self.lines(), [])                                  # still talking: nothing
        self.talk(16 * 60)                                                  # 16 min without a prompt: left
        self.assertEqual(subprocess.run([sys.executable, THREAD, "talking", "demo"], env=self.e.env).returncode, 1)
        self.e.run("watch")
        out = self.lines()
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith("add --wake needs thread 'demo': the owner left its window"), out[0])
        self.assertIn("still open for them: needs: replace the recovery code", out[0])
        self.e.run("watch")
        self.assertEqual(len(self.lines()), 1)                              # once

    def test_a_held_needs_the_inbox_did_not_take_goes_out_at_the_next_watch(self):
        self.e.run("needs", "demo", "replace the recovery code")
        self.e.run("hold", "demo", "needs")
        self.talk(16 * 60)
        inbox = os.path.join(self.e.dir, ".local", "bin", "inbox")
        with open(inbox) as f:
            good = f.read()
        with open(inbox, "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        self.e.run("watch")
        with open(inbox, "w") as f:
            f.write(good)
        for _ in range(2):
            self.e.run("watch")
        out = [l for l in self.lines() if "the owner left its window" in l]
        self.assertEqual(len(out), 1, self.lines())

    def test_a_thread_whose_session_is_gone_is_not_shown_as_working(self):
        """A reboot or a crash runs no stop hook, so the bar kept counting it as working."""
        progress = os.path.join(self.e.dir, "state", "agentic", "progress")
        os.makedirs(progress, exist_ok=True)
        now = time.time()
        self.threads([("runs", "1/2 x", "working")])
        with open(os.path.join(self.e.dir, "screen-0"), "w") as f:
            f.write("✻ Thinking… (esc to interrupt)\n")
        for n in ("fresh", "gone"):
            self.e.state(n, "s-" + n, progress="1/2 x")
        for n, at in (("runs", now - 600), ("fresh", now - 5), ("gone", now - 600), ("demo", now - 600)):
            with open(os.path.join(progress, n + ".json"), "w") as f:
                json.dump({"name": n, "state": "needs you" if n == "demo" else "working", "detail": "x", "at": int(at),
                           "since": int(at)}, f)
        self.e.run("watch")
        got = {}
        for n in ("runs", "fresh", "gone", "demo"):
            with open(os.path.join(progress, n + ".json")) as f:
                got[n] = json.load(f)["state"]
        self.assertEqual((got["fresh"], got["gone"], got["demo"]), ("working", "idle", "needs you"))
        self.assertEqual(got["runs"], "working")

    def test_a_failed_claude_agents_does_not_make_a_working_thread_look_gone(self):
        progress = os.path.join(self.e.dir, "state", "agentic", "progress")
        os.makedirs(progress, exist_ok=True)
        at = int(time.time() - 600)
        with open(os.path.join(progress, "demo.json"), "w") as f:            # no window of its own (an adopted one)
            json.dump({"name": "demo", "state": "working", "detail": "x", "at": at, "since": at}, f)
        with open(os.path.join(self.e.dir, ".local", "bin", "claude"), "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        self.e.run("watch")
        with open(os.path.join(progress, "demo.json")) as f:
            self.assertEqual(json.load(f)["state"], "working")

    def test_the_watch_finds_lead_without_local_bin_in_its_path(self):
        local = os.path.join(self.e.dir, ".local", "bin")
        with open(os.path.join(local, "lead"), "w") as f:
            f.write(f'#!/bin/sh\necho "$*" >> {self.e.dir}/lead-calls\ncommand -v inbox >> {self.e.dir}/lead-calls\n')
        os.chmod(os.path.join(local, "lead"), 0o755)
        self.e.env["PATH"] = self.bin + ":/usr/bin:/bin"                      # what a systemd timer has
        self.e.run("watch")
        calls = open(os.path.join(self.e.dir, "lead-calls")).read().splitlines()
        self.assertEqual(calls, ["waits --slept 0", os.path.join(local, "inbox")])

    def test_a_needs_set_mid_turn_is_held_and_a_released_needs_counts_as_told(self):
        self.talk(60)
        self.e.env["AGENTIC_THREAD"] = "demo"                              # the thread's own call
        self.e.run("needs", "demo", "sign the form")
        del self.e.env["AGENTIC_THREAD"]
        self.assertEqual(self.lines(), [])                                  # `thread needs` woke nobody
        self.assertTrue(os.path.exists(os.path.join(self.e.dir, "state", "agentic", "held", "demo.json")))
        self.talk(16 * 60)
        self.e.run("watch")
        self.assertEqual(len(self.lines()), 1)
        tp = os.path.join(self.e.projects, "s-demo.jsonl")
        self.assertEqual(self.e.run("signal", "demo", "--transcript", tp), "needs\tsign the form\tnotified\towner\n")

    def test_the_sound_goes_by_who_started_the_turn_and_what_is_new(self):
        """2026-12-18: three sounds in four minutes for one known need, each after a reviewer's message."""
        os.makedirs(os.path.join(self.e.dir, "state", "agentic", "run"), exist_ok=True)
        now = time.time() - T0
        owner = dict(prompt(now - 3000, "look at it"), origin={"kind": "human"}, promptSource="typed")
        peer = dict(prompt(now - 60, "<cross-session-message> review 8"), isMeta=True, promptSource="system",
                    origin={"kind": "peer", "name": "demo-review", "from": "uds:/x"})
        notice = dict(prompt(now - 50, "[Cross-session idle notice]"), isMeta=True, promptSource="system")
        queued = {"type": "attachment", "timestamp": peer["timestamp"],
                  "attachment": {"type": "queued_command", "prompt": "and the other one", "origin": {"kind": "human"}}}
        self.e.run("step", "demo", "1/3", "parked")
        self.e.env["THREAD_AWAY"] = "the screen is locked"                  # so nothing is held for a talk

        def bell(*entries):
            tp = self.e.transcript("s-demo", [*entries, answer(now - 10)])
            out = self.e.run("signal", "demo", "--transcript", tp).rstrip("\n").split("\t")
            return out[0], (out + [""])[3]
        self.e.env["AGENTIC_THREAD"] = "demo"                              # the thread's own call tells
        self.e.run("needs", "demo", "sign the form")
        self.assertEqual(bell(owner, answer(now - 2990), peer), ("needs", "quiet"))
        self.assertEqual(bell(owner, answer(now - 2990), notice), ("needs", "quiet"))
        self.assertEqual(bell(owner), ("needs", "owner"))                   # the owner wrote, it waits again
        self.assertEqual(bell(peer, queued), ("needs", "owner"))            # they typed while it ran
        carry = dict(prompt(now - 40, "Automatic message (thread watch): the connection was lost"),
                     origin={"kind": "human"}, promptSource="typed")
        self.assertEqual(bell(owner, carry), ("needs", "owner"))            # cut off by an outage, then continued
        self.assertEqual(bell(owner, answer(now - 2990), peer, carry), ("needs", "quiet"))
        told = [os.path.join(r, f) for r, _, fs in os.walk(self.e.dir) for f in fs if f.endswith(".needs-told")]
        with open(told[0], "w") as f:
            f.write("an older need")
        self.assertEqual(bell(owner, answer(now - 2990), peer), ("needs", ""))      # changed: it sounds

    def test_its_window_in_front_keeps_the_lines_held(self):
        foot = os.path.join(self.e.dir, "foot")
        shutil.copy(shutil.which("sleep"), foot)
        proc = subprocess.Popen([foot, "60"])
        self.addCleanup(proc.kill)
        self.threads([("demo", "2/3 waiting", "idle")])                    # window %0
        with open(os.path.join(self.bin, "hyprctl"), "w") as f:
            f.write(f'#!/bin/sh\necho \'{{"pid": {proc.pid}}}\'\n')
        os.chmod(os.path.join(self.bin, "hyprctl"), 0o755)
        with open(self.wins + ".clients", "w") as f:
            f.write(f"{proc.pid}:%0\n")
        self.e.run("needs", "demo", "sign the form")
        self.talk(16 * 60)                                                  # no prompt for a while, but in front
        self.e.run("hold", "demo", "needs")
        self.e.run("watch")
        self.assertEqual(self.lines(), [])
        os.remove(self.wins + ".clients")                                   # another window now
        self.e.run("watch")
        self.assertEqual(len(self.lines()), 1)

    def test_a_job_finished_while_held_is_queued_without_a_wake(self):
        self.talk(60)
        self.e.run("hold", "demo", "done")
        self.talk(16 * 60)
        self.e.run("watch")
        self.assertEqual(len(self.lines()), 1)
        self.assertTrue(self.lines()[0].startswith("add done thread 'demo': finished while the owner was in its"))

    def test_the_same_open_needs_is_released_once_until_the_owner_was_back(self):
        # 2026-12-17: a thread's needs was released at 15:58 and again at 16:03, unchanged, screen locked.
        self.e.run("needs", "demo", "sign the form")
        self.talk(16 * 60)
        for _ in range(2):
            self.e.run("hold", "demo", "needs")
            self.e.run("watch")
        self.assertEqual(len(self.lines()), 1)
        self.e.run("needs", "demo", "sign the other form")               # changed: told again
        self.e.run("hold", "demo", "needs")
        self.e.run("watch")
        self.assertEqual(len(self.lines()), 2)
        self.talk(17 * 60)                                                  # the owner was back after the release
        with open(os.path.join(self.e.threads, ".run", "demo.released")) as f:
            r = json.load(f)
        r["at"] -= 3600                                                     # released before that prompt
        with open(os.path.join(self.e.threads, ".run", "demo.released"), "w") as f:
            json.dump(r, f)
        self.e.run("hold", "demo", "needs")
        self.e.run("watch")
        self.assertEqual(len(self.lines()), 3)

    def test_a_lock_releases_at_once_and_nothing_open_sends_nothing(self):
        self.talk(60)
        self.e.run("hold", "demo", "paused 2/3")
        self.e.env["THREAD_AWAY"] = "the screen is locked"
        self.e.run("watch")
        self.assertEqual(self.lines(), [])                                  # read in its window, nothing open
        self.assertFalse(os.path.exists(os.path.join(self.e.dir, "state", "agentic", "held", "demo.json")))
        self.e.run("needs", "demo", "sign the form")
        self.e.run("hold", "demo", "needs")
        self.e.run("watch")
        self.assertIn("(the screen is locked); still open for them: needs: sign the form", self.lines()[0])


class StepDisplayTest(WatchBase):
    """progress, list and list --json show "step 4 of ~7, updated 40 min ago", never a percent, and mark a working
    thread whose counter hasn't moved past the p90 step gap (2026-12-15: the main chat read 2/7 for a thread at 4/7)."""

    def setup(self, step_ago, since_ago, state="working", gaps=None, progress="4/7 tests"):
        now = time.time()
        self.threads([("demo", progress, "busy" if state == "working" else "idle")])
        ts = [now - 86400]                                     # another session's step calls, `gaps` apart
        for g in gaps or []:
            ts.append(ts[-1] + g)
        events = [{"thread": "other", "session": "s-other", "event": "step", "ts": t} for t in ts]
        events.append({"thread": "demo", "session": "s-demo", "event": "start", "ts": now - 5 * 3600})
        events.append({"thread": "demo", "session": "s-demo", "event": "step", "ts": now - step_ago, "done": 4,
                       "total": 7})
        os.makedirs(os.path.dirname(self.e.log), exist_ok=True)
        with open(self.e.log, "w") as f:
            f.writelines(json.dumps(dict(e, model="opus")) + "\n" for e in events)
        d = os.path.join(self.e.dir, "state", "agentic", "progress")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "demo.json"), "w") as f:
            json.dump({"name": "demo", "state": state, "detail": "Bash: make", "at": now, "since": now - since_ago}, f)

    def row(self):
        return [r for r in json.loads(self.e.run("list", "--json")) if r["name"] == "demo"][0]

    def test_steps_show_as_step_of_about_with_their_age_and_no_percent(self):
        self.setup(step_ago=40 * 60, since_ago=45 * 60)
        for out in (self.e.run("progress"), self.e.run("progress", "--brief"), self.e.run("list")):
            self.assertIn("step 4 of ~7, updated 40 min ago", out)
            self.assertNotIn("stale", out)
            self.assertNotIn("%  ", out)
            self.assertNotIn("\u2588", out)
        self.assertIn("next: tests", self.e.run("progress"))
        r = self.row()
        self.assertEqual((r["step"], r["total"], r["step_minutes"], r["step_stale"]), (4, 7, 40, False))

    def test_a_working_thread_without_a_step_past_fifty_minutes_is_stale(self):
        self.setup(step_ago=70 * 60, since_ago=80 * 60)
        for out in (self.e.run("progress"), self.e.run("progress", "--brief"), self.e.run("list")):
            self.assertIn("step 4 of ~7, updated 1 h 10 min ago", out)
            self.assertIn("step counter stale (no `thread step` for 1 h 10 min, usually under 50 min), check its "
                          "screen", out)
        self.assertTrue(self.row()["step_stale"])

    def test_a_new_job_in_a_running_session_or_an_idle_thread_is_not_stale(self):
        self.setup(step_ago=3 * 3600, since_ago=10 * 60, progress="7/7 done")    # new job 10 min ago
        out = self.e.run("progress")
        self.assertIn("all 7 steps done, updated 3 h 0 min ago", out)
        self.assertNotIn("stale", out)
        self.setup(step_ago=3 * 3600, since_ago=3 * 3600, state="idle")
        self.assertNotIn("stale", self.e.run("progress"))
        self.assertFalse(self.row()["step_stale"])

    def test_the_threshold_is_the_p90_step_gap_from_the_log(self):
        self.setup(step_ago=25 * 60, since_ago=30 * 60, gaps=[10 * 60] * 30)     # p90 10 min, kept at 20 at least
        self.assertIn("usually under 20 min", self.e.run("progress"))
        self.setup(step_ago=25 * 60, since_ago=30 * 60, gaps=[10 * 60] * 5)      # too few gaps: 50 min
        self.assertNotIn("stale", self.e.run("progress"))


class WatchTest(WatchBase):
    def test_idle_at_the_prompt_never_stalls_only_a_turn_that_runs(self):
        # willhaben on 2026-11-21: idle at 5/6, waiting until the owner frees Chrome, flagged at 17:14 and 17:34
        self.threads([("misc", "0/1 waiting for the first job", "idle"), ("waits", "5/6 waiting for Chrome", "idle"),
                      ("stuck", "2/6 x", "busy")])
        self.assertEqual(self.stalled_after_ten_minutes(), ["stuck"])

    def test_one_line_per_quiet_period_even_when_the_file_changes(self):
        self.threads([("stuck", "2/6 x", "busy")])
        tp = self.e.transcript("s-stuck", [prompt(0), bash(5, "t1", "sleep 9999")])
        old = time.time() - 3600
        os.utime(tp, (old, old))
        self.assertEqual(self.stalled_after_ten_minutes(), ["stuck"])
        with open(tp, "a") as f:                                    # bookkeeping without a timestamp
            f.write(json.dumps({"type": "data-flow-records"}) + "\n")
        os.utime(tp, (old + 60, old + 60))                          # a newer file time, still long ago
        self.assertEqual(self.stalled_after_ten_minutes(), ["stuck"])   # still the one line
        with open(tp, "a") as f:                                    # real progress, then quiet again
            f.write(json.dumps(result(3000, "t1", "ok")) + "\n")
        self.assertEqual(self.stalled_after_ten_minutes(), ["stuck", "stuck"])

    def test_background_work_is_waiting_not_stalled(self):
        # cabinet-renders on 2026-11-20: its turn ended with a render-queue watcher running in a background shell
        rows = [("renders", "4/6 queued", "idle"), ("agents", "2/5 sweeping", "busy"), ("said", "1/3 x", "idle"),
                ("stuck", "1/3 x", "busy")]
        self.threads(rows)
        with open(os.path.join(self.e.dir, "screen-0"), "w") as f:
            f.write("✻ Worked for 43s · 1 shell still running\n❯\n  ⏵⏵ auto mode on · 1 shell · ↓ to manage\n")
        with open(os.path.join(self.e.dir, "screen-1"), "w") as f:
            f.write("✻ Sweeping\n❯\n  ⏵⏵ auto mode on · 2 background agents\n")
        progress = os.path.join(self.e.dir, "state", "agentic", "progress")
        os.makedirs(progress)
        with open(os.path.join(progress, "said.json"), "w") as f:
            json.dump({"name": "said", "state": "working", "detail": "in the background: 1 shell"}, f)
        self.assertEqual(self.stalled_after_ten_minutes(), ["stuck"])

    def test_misc_stuck_working_still_stalls(self):
        self.threads([("misc", "0/1 waiting", "busy")])
        self.assertEqual(self.stalled_after_ten_minutes(), ["misc"])


class ProcWatchBase(WatchBase):
    """Watch tests with real processes (a stand-in claude and its shell), killed by process group afterwards."""

    def setUp(self):
        super().setUp()
        self.e.env["THREAD_STALL_CPU"] = "0.001"                  # 0.6 s over the 10 min the test pretends
        self.procs = []
        self.lock = os.path.join(self.e.dir, "demo.lock")
        open(self.lock, "w").close()

    def tearDown(self):
        import signal
        for p in self.procs:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
            p.wait()
        super().tearDown()

    def bar(self):
        """What the bar reads: ~/.cache/agentic-threads.json by name."""
        with open(os.path.join(self.e.dir, "cache", "agentic-threads.json")) as f:
            return {p["name"]: p for p in json.load(f)}

    def start(self, cmd):
        p = subprocess.Popen(cmd, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.procs.append(p)
        return p


class BackgroundStallTest(ProcWatchBase):
    """A thread whose work runs in a background shell: stalled when that work uses no CPU for 20 min and the
    transcript stays still; a busy tree, or a queue behind a busy lock holder, is not (consult 2026-12-03)."""

    def thread_running(self, shell_cmd):
        """A stand-in claude whose shell child runs shell_cmd, shown with a background shell."""
        claude = self.start([sys.executable, "-c", "import subprocess, sys, time; subprocess.Popen(['sh', '-c', "
                             "sys.argv[1]]); time.sleep(120)", shell_cmd])
        self.threads([("demo", "2/5 x", "busy")])
        with open(self.agents, "w") as f:
            json.dump([{"sessionId": "s-demo", "status": "busy", "pid": claude.pid}], f)
        with open(os.path.join(self.e.dir, "screen-0"), "w") as f:
            f.write("✻ Waiting\n❯\n  ⏵⏵ auto mode on · 1 shell · ↓ to manage\n")
        self.e.transcript("s-demo", [prompt(0), bash(5, "t1", "run the check in the background")])
        time.sleep(0.5)

    def lines_after_twenty_minutes(self, quiet=1500):
        self.e.run("watch")
        watch = os.path.join(self.e.dir, "state", "agentic", "watch")
        with open(watch + ".cpu.json") as f:
            c = json.load(f)
        c["at"] -= 600
        c["mono"] -= 600
        with open(watch + ".cpu.json", "w") as f:
            json.dump(c, f)
        with open(os.path.join(watch, "demo.json")) as f:
            w = json.load(f)
        w["busy_at"] -= quiet
        with open(os.path.join(watch, "demo.json"), "w") as f:
            json.dump(w, f)
        time.sleep(1.5)
        self.e.run("watch")
        try:
            return open(self.added).read().splitlines()
        except OSError:
            return []

    def test_an_idle_sleep_loop_stalls_once_with_what_it_runs(self):
        self.thread_running("while :; do sleep 30; done")
        lines = self.lines_after_twenty_minutes()
        self.assertEqual(len(lines), 1)
        self.assertIn("'demo' looks stalled since", lines[0])
        self.assertIn("`sleep 30`", lines[0])
        self.assertIn("--wake stalled", lines[0])
        self.assertEqual((self.bar()["demo"]["state"], self.bar()["demo"]["signal"]), ("stuck", "stalled"))
        self.e.run("watch")                                          # the same spell: no second line
        self.assertEqual(len(open(self.added).read().splitlines()), 1)
        self.assertEqual(self.bar()["demo"]["state"], "stuck")
        self.e.transcript("s-demo", [prompt(0), {**answer(0, "The next part runs."), "timestamp": now_iso()}])
        self.e.run("watch")
        self.assertEqual(self.bar()["demo"]["state"], "working")

    def test_work_that_moves_for_a_moment_and_stalls_again_is_stuck_again(self):
        go, stop = os.path.join(self.e.dir, "go"), os.path.join(self.e.dir, "stop")
        self.thread_running(f"while [ ! -e {go} ]; do sleep 2; done; while [ ! -e {stop} ]; do :; done; "
                            "while :; do sleep 30; done")
        self.assertEqual(len(self.lines_after_twenty_minutes()), 1)
        open(go, "w").close()
        time.sleep(4)
        self.e.run("watch")
        self.assertEqual(self.bar()["demo"]["state"], "working")
        open(stop, "w").close()
        time.sleep(1)
        self.assertEqual(len(self.lines_after_twenty_minutes()), 1)          # stuck again, but no second line
        self.assertEqual(self.bar()["demo"]["state"], "stuck")

    # What Claude Code's grep function does to the shell of a call: its name and command line become "_".
    RENAMED = "exec zsh -fc 'jobs -Z _; while :; do sleep 10; done'"

    def turn_ended(self):
        said = answer(9, "It goes on once the game is closed.")
        said["message"]["stop_reason"] = "end_turn"
        self.e.transcript("s-demo", [prompt(0), bash(5, "t1", "check the game"), result(6, "t1", "open"), said])

    def test_a_polling_loop_after_the_turn_is_a_wait(self):
        """2026-12-26: a loop waited until a game had been closed for 10 minutes; "no process of its own runs"."""
        self.thread_running(self.RENAMED)
        self.turn_ended()
        self.assertEqual(self.lines_after_twenty_minutes(), [])
        self.assertEqual(self.lines_after_twenty_minutes(2 * 3600), [])      # 14:15 the same day: a line after 2 h

    def test_a_waiter_marked_stuck_is_working_again(self):
        self.thread_running(self.RENAMED)                                    # its turn still runs: stalled
        self.assertEqual(len(self.lines_after_twenty_minutes()), 1)
        self.assertEqual(self.bar()["demo"]["state"], "stuck")
        self.turn_ended()
        self.e.run("watch")
        self.assertEqual(self.bar()["demo"]["state"], "working")

    def test_other_waits_after_the_turn(self):
        """A loop whose check takes most of its time, and one long sleep."""
        for cmd in ("while :; do timeout 0.7 tail -f /dev/null; done", "sleep 9000; true"):
            with self.subTest(cmd):
                self.thread_running(cmd)
                self.turn_ended()
                self.assertEqual(self.lines_after_twenty_minutes(2 * 3600), [])

    def test_a_hung_command_after_the_turn_stalls_after_two_hours(self):
        """Alone, next to a waiter in the same shell, and a sleep without an end."""
        hangs = HungTest.HANGS
        for n, cmd in enumerate((hangs + "; true", hangs + " & while :; do sleep 10; done", "sleep infinity; true")):
            with self.subTest(cmd):
                if os.path.exists(self.added):
                    os.remove(self.added)
                shutil.rmtree(os.path.join(self.e.dir, "state", "agentic", "watch"), ignore_errors=True)
                self.thread_running(cmd)
                self.turn_ended()
                self.assertEqual(self.lines_after_twenty_minutes(), [])
                lines = self.lines_after_twenty_minutes(2 * 3600)
                self.assertEqual(len(lines), 1)
                self.assertIn("sleep infinity" if n == 2 else "import signal", lines[0])

    def test_a_renamed_shell_in_a_running_turn_stalls_with_what_it_runs(self):
        self.thread_running(self.RENAMED)
        lines = self.lines_after_twenty_minutes()
        self.assertEqual(len(lines), 1)
        self.assertIn("`sleep 10`", lines[0])

    def test_after_the_turn_a_shell_that_is_gone_stalls(self):
        self.thread_running("true")
        self.turn_ended()
        lines = self.lines_after_twenty_minutes()
        self.assertEqual(len(lines), 1)
        self.assertIn("no process of its own runs", lines[0])

    def test_after_the_turn_a_wait_for_an_idle_lock_holder_stalls(self):
        self.start(["flock", self.lock, "sleep", "120"])
        time.sleep(0.3)
        self.thread_running(f"flock {self.lock} true; true")
        self.turn_ended()
        lines = self.lines_after_twenty_minutes()
        self.assertEqual(len(lines), 1)
        self.assertIn("which is idle", lines[0])

    def test_a_live_monitor_or_a_named_start_time_is_waiting(self):
        self.thread_running("while :; do sleep 30; done")
        monitor = {"type": "assistant", "timestamp": now_iso(-25 * 60), "message": {"content": [
            {"type": "tool_use", "id": "m1", "name": "Monitor",
             "input": {"command": "tail -n0 -F demo.log", "description": "demo", "timeout_ms": 1_800_000}}]}}
        self.e.transcript("s-demo", [prompt(0), monitor])             # armed 25 min ago, until 5 min from now
        self.assertEqual(self.lines_after_twenty_minutes(), [])
        at = datetime.now() + timedelta(minutes=30)
        said = {"type": "assistant", "timestamp": now_iso(-25 * 60),
                "message": {"content": [{"type": "text", "text": f"Round 2 starts at {at:%H:%M}."}]}}
        ended = {"type": "user", "timestamp": now_iso(-24 * 60), "message": {"content": "<task-notification>"
                 "<tool-use-id>m1</tool-use-id><status>killed</status></task-notification>"}}
        self.e.transcript("s-demo", [prompt(0), monitor, ended, said])
        self.assertEqual(self.lines_after_twenty_minutes(), [])

    def test_a_monitor_that_ended_and_a_past_time_still_stall(self):
        self.thread_running("while :; do sleep 30; done")
        monitor = {"type": "assistant", "timestamp": now_iso(-25 * 60), "message": {"content": [
            {"type": "tool_use", "id": "m1", "name": "Monitor", "input": {"command": "tail -F demo.log"}}]}}
        said = {"type": "assistant", "timestamp": now_iso(-25 * 60), "message": {"content": [
            {"type": "text", "text": f"Landed at {datetime.now() - timedelta(minutes=40):%H:%M}."}]}}
        self.e.transcript("s-demo", [prompt(0), monitor, said])      # default 5 min: long over
        self.assertEqual(len(self.lines_after_twenty_minutes()), 1)

    def test_a_tree_that_uses_cpu_is_working(self):
        self.thread_running("sh -c 'while :; do :; done'; true")
        self.assertEqual(self.lines_after_twenty_minutes(), [])

    def test_a_queue_behind_a_busy_lock_holder_waits(self):
        self.start(["flock", self.lock, "sh", "-c", "while :; do :; done"])
        time.sleep(0.3)
        self.thread_running(f"flock {self.lock} true; true")
        self.assertEqual(self.lines_after_twenty_minutes(), [])

    def test_a_wait_for_an_idle_lock_holder_stalls_and_names_the_lock(self):
        self.start(["flock", self.lock, "sleep", "120"])
        time.sleep(0.3)
        self.thread_running(f"flock {self.lock} true; true")
        lines = self.lines_after_twenty_minutes()
        self.assertEqual(len(lines), 1)
        self.assertIn("waits for", lines[0])
        self.assertIn("demo.lock", lines[0])
        self.assertIn("which is idle", lines[0])


def now_iso(sec=0.0):
    return datetime.fromtimestamp(time.time() + sec, timezone.utc).isoformat().replace("+00:00", "Z")


class HungTest(ProcWatchBase):
    """A Bash call in the foreground whose own processes use no CPU: one [hung] line after HUNG_AFTER of awake
    time, shown in progress; a busy call is not hung; a suspend counts as no time at all (2026-12-04: a test
    binary in a futex wait, most of its "30 min" a suspend)."""

    HANGS = f"{sys.executable} -S -c 'import signal; signal.alarm(120); signal.pause()'"

    def setUp(self):
        super().setUp()
        self.e.env["THREAD_HUNG_CPU"] = "0.001"                   # 0.3 s over the 5 min the test pretends

    def calling(self, shell_cmd, footer="esc to interrupt"):
        """A stand-in claude whose shell child runs shell_cmd as the transcript's unanswered Bash call."""
        claude = self.start([sys.executable, "-c", "import subprocess, sys, time; subprocess.Popen(['sh', '-c', "
                             "sys.argv[1]]); time.sleep(120)", shell_cmd])
        self.threads([("demo", "2/5 x", "busy")])
        with open(self.agents, "w") as f:
            json.dump([{"sessionId": "s-demo", "status": "busy", "pid": claude.pid}], f)
        with open(os.path.join(self.e.dir, "screen-0"), "w") as f:
            f.write(f"✻ Running\n❯\n  ⏵⏵ auto mode on · {footer}\n")
        call = {"type": "assistant", "timestamp": now_iso(-1), "message": {"content": [
            {"type": "tool_use", "id": "t9", "name": "Bash", "input": {"command": "cargo test -q demo"}}]}}
        self.e.transcript("s-demo", [{"type": "user", "timestamp": now_iso(-5), "message": {"content": "go"}}, call])
        time.sleep(0.5)

    def shift(self, wall, awake=None, **fields):
        """Pretend the last watch run was `wall` s ago, `awake` s of it awake; move fields of demo's state back."""
        watch = os.path.join(self.e.dir, "state", "agentic", "watch")
        with open(watch + ".cpu.json") as f:
            c = json.load(f)
        c["at"] -= wall
        c["mono"] -= wall if awake is None else awake
        with open(watch + ".cpu.json", "w") as f:
            json.dump(c, f)
        with open(os.path.join(watch, "demo.json")) as f:
            w = json.load(f)
        for k, v in fields.items():
            if k in w:
                w[k] -= v
        with open(os.path.join(watch, "demo.json"), "w") as f:
            json.dump(w, f)

    def lines(self):
        try:
            with open(self.added) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def five_idle_minutes(self):
        self.e.run("watch")                     # the first snapshot
        self.shift(300)
        time.sleep(1)
        self.e.run("watch")                     # the call is seen idle
        self.shift(300, hung_at=300, fp_at=660)
        time.sleep(1)
        self.e.run("watch")

    def test_an_idle_foreground_call_is_hung_once_and_progress_shows_it(self):
        self.calling(self.HANGS + "; true")
        self.five_idle_minutes()
        lines = self.lines()
        self.assertEqual(len(lines), 1, lines)  # the screen rule, quiet for 11 min too, leaves it to this one
        self.assertIn("--wake hung thread 'demo' hung? its Bash call `cargo test -q demo`", lines[0])
        self.assertIn("import signal", lines[0])
        self.assertIn("thread send --now demo", lines[0])
        self.e.run("watch")
        self.assertEqual(len(self.lines()), 1)
        out = self.e.run("progress", "--brief")
        self.assertIn("demo stuck", out)
        self.assertEqual(self.bar()["demo"]["signal"], "hung")
        self.assertIn("cargo test -q demo", self.bar()["demo"]["detail"])
        self.assertIn("hung? its Bash call used no CPU for 5+ min: `cargo test -q demo`", out)

    def test_a_planned_sleep_is_not_hung_before_its_end(self):
        """2026-12-24: `sleep 420; cd ...; for f in ...` was reported after 6 min."""
        self.calling("sleep 420; true")
        self.e.run("watch")
        self.shift(300)
        time.sleep(1)
        self.e.run("watch")
        for _ in range(2):                                      # 400 s into the 420
            self.shift(200, hung_at=200, fp_at=660)
            time.sleep(1)
            self.e.run("watch")
            self.assertEqual(self.lines(), [])
        self.assertNotIn("hung?", self.e.run("progress", "--brief"))
        self.shift(300, hung_at=300 + 30)                       # and 5 min past its end
        time.sleep(1)
        self.e.run("watch")
        self.assertEqual(len(self.lines()), 1)
        self.assertIn("hung?", self.lines()[0])

    def test_what_hangs_after_a_planned_sleep_is_hung(self):
        flag = os.path.join(self.e.dir, "go")
        self.calling(f"timeout 5 sleep 420; touch {flag}; {self.HANGS}; true")
        self.e.run("watch")
        self.shift(200)
        time.sleep(1)
        self.e.run("watch")
        while not os.path.exists(flag):
            time.sleep(0.2)
        self.shift(420, hung_at=420)
        time.sleep(1)
        self.e.run("watch")
        self.assertEqual(self.lines(), [])                      # its own five minutes start with the sleep's end
        self.shift(300, hung_at=300)
        time.sleep(1)
        self.e.run("watch")
        self.assertEqual(len(self.lines()), 1)

    def test_a_shell_that_renamed_itself_is_seen(self):
        self.calling(f'exec zsh -fc "jobs -Z _; {self.HANGS}; true"')
        self.five_idle_minutes()
        self.assertEqual(len(self.lines()), 1)

    def test_a_planned_sleep_in_a_renamed_shell_is_not_hung(self):
        self.calling("exec zsh -fc 'jobs -Z _; sleep 420; true'")
        self.five_idle_minutes()
        self.assertEqual(self.lines(), [])

    def test_a_hang_next_to_a_sleep_is_hung(self):
        self.calling(self.HANGS + " & sleep 420; true")
        self.five_idle_minutes()
        self.assertEqual(len(self.lines()), 1)

    def test_a_sleep_without_an_end_is_hung(self):
        self.calling("timeout 100 sleep infinity; true")
        self.five_idle_minutes()
        self.assertEqual(len(self.lines()), 1)

    def test_a_hung_call_that_uses_cpu_again_is_working(self):
        flag = os.path.join(self.e.dir, "go")
        self.calling(f"while [ ! -e {flag} ]; do sleep 1; done; while :; do :; done")
        self.e.env["THREAD_HUNG_CPU"] = "0.05"          # the waiting loop starts a sleep a second
        self.five_idle_minutes()
        self.assertEqual(self.bar()["demo"]["state"], "stuck")
        self.e.env["THREAD_HUNG_CPU"] = "0.001"
        open(flag, "w").close()
        time.sleep(3)
        self.e.run("watch")
        self.assertEqual(self.bar()["demo"]["state"], "working")
        self.assertNotIn("signal", self.bar()["demo"])

    def test_a_bare_runs_hung_mark_stays_until_its_transcript_moves(self):
        self.calling(self.HANGS + "; true")
        self.e.state("demo", "s-demo", origin="bare", progress="2/5 x")
        os.makedirs(os.path.join(self.e.dir, "state", "agentic", "progress"), exist_ok=True)
        self.five_idle_minutes()
        self.e.run("watch")
        self.e.run("progress", "--brief")
        self.assertEqual((self.bar()["demo"]["state"], self.bar()["demo"]["signal"]), ("stuck", "hung"))
        self.e.transcript("s-demo", [{**answer(0, "On it."), "timestamp": now_iso(2)}])
        self.e.run("progress", "--brief")
        self.assertEqual((self.bar()["demo"]["state"], self.bar()["demo"]["signal"]), ("working", "bare"))

    def test_a_stuck_thread_whose_session_is_gone_is_idle(self):
        self.calling(self.HANGS + "; true")
        self.five_idle_minutes()
        self.assertEqual(self.bar()["demo"]["state"], "stuck")
        for f, text in ((self.agents, "[]"), (self.wins, "")):
            with open(f, "w") as h:
                h.write(text)
        self.e.run("watch")
        self.assertEqual(self.bar()["demo"]["state"], "idle")
        self.assertNotIn("signal", self.bar()["demo"])

    def test_a_chats_question_that_is_gone_from_its_screen_is_dropped(self):
        rec = os.path.join(self.e.dir, "state", "claude-sessions")
        os.makedirs(rec, exist_ok=True)
        os.makedirs(os.path.join(self.e.dir, "cache"), exist_ok=True)
        summary = os.path.join(self.e.dir, "cache", "claude-waiting.json")
        row = {"id": "c1", "name": "my-chat", "pane": "%0", "ask": True, "why": "needs your permission"}
        for screen, left in (("❯ 1. Yes\n  2. No\nEsc to cancel\n", 1), ("⎿ Interrupted by user\n❯\n", 0)):
            with open(os.path.join(rec, "c1.json"), "w") as f:
                json.dump({**row, "waiting": int(time.time()) - 300}, f)
            with open(summary, "w") as f:
                json.dump([{**row, "since": int(time.time()) - 300}], f)
            with open(os.path.join(self.e.dir, "screen-0"), "w") as f:
                f.write(screen)
            self.e.run("watch")
            with open(summary) as f:
                self.assertEqual(len(json.load(f)), left)
            with open(os.path.join(rec, "c1.json")) as f:
                self.assertEqual("ask" in json.load(f), bool(left))

    def test_an_idle_call_next_to_a_background_shell_is_hung_too(self):
        self.calling(self.HANGS + "; true", footer="1 shell · esc to interrupt")
        self.five_idle_minutes()
        self.assertEqual(len(self.lines()), 1)
        self.assertIn("hung?", self.lines()[0])

    def test_a_call_that_uses_cpu_is_not_hung(self):
        self.calling("sh -c 'while :; do :; done'; true")
        self.five_idle_minutes()
        self.assertEqual(self.lines(), [])
        self.assertNotIn("hung?", self.e.run("progress", "--brief"))

    def test_a_suspend_is_not_idle_time(self):
        self.calling(self.HANGS + "; true")
        self.e.run("watch")
        self.shift(300)
        time.sleep(1)
        self.e.run("watch")
        self.shift(1620, awake=120, hung_at=1620)  # 27 min on the wall clock, 2 of them awake
        time.sleep(1)
        self.e.run("watch")
        self.assertEqual(self.lines(), [])
        self.shift(300, hung_at=300)               # 5 more awake minutes: now it is
        time.sleep(1)
        self.e.run("watch")
        self.assertEqual(len(self.lines()), 1)

    def test_a_suspend_is_no_quiet_time_on_screen_either(self):
        self.threads([("demo", "2/5 x", "busy")])
        self.e.transcript("s-demo", [prompt(0)])
        self.e.run("watch")
        self.shift(1320, awake=120, fp_at=1320)    # 22 min on the wall clock, 2 awake
        self.e.run("watch")
        self.assertEqual(self.lines(), [])
        # Right after a resume 3 awake minutes are enough (consult 2026-12-15: a dead stream after the suspend)
        self.shift(120, fp_at=120, woke=120)       # 2 more awake: 4 min quiet, all after the resume
        self.e.run("watch")
        self.assertEqual(len(self.lines()), 1)
        self.assertIn("'demo' stuck? nothing new for 4 min mid-turn since the laptop woke", self.lines()[0])

    def test_without_a_suspend_five_quiet_minutes_are_not_stuck_yet(self):
        self.threads([("demo", "2/5 x", "busy")])
        self.e.transcript("s-demo", [prompt(0)])
        self.e.run("watch")
        self.shift(300, fp_at=300)
        self.e.run("watch")
        self.assertEqual(self.lines(), [])
        self.shift(300, fp_at=300)
        self.e.run("watch")
        self.assertIn("nothing new for 10 min mid-turn:", self.lines()[0])


class StuckTest(WatchBase):
    """2026-12-15: two threads sat for an hour and showed as working. One had an API error at its prompt after a
    suspend, one a dead stream with no error, and stale question rounds kept both out of the watch."""

    FOOT = ("─" * 40, "❯ ", "─" * 40, "  Opus 5.5 · context 7%")
    RUNNING = ("─" * 40, "❯ ", "─" * 40, "  ⏵⏵ auto mode on · esc to interrupt")

    def screen(self, i, *lines):
        with open(os.path.join(self.e.dir, f"screen-{i}"), "w") as f:
            f.write("\n".join(lines) + "\n")

    def set_progress(self, name, state, at=None):
        d = os.path.join(self.e.dir, "state", "agentic", "progress")
        os.makedirs(d, exist_ok=True)
        at = at or int(time.time()) - 120
        with open(os.path.join(d, name + ".json"), "w") as f:
            json.dump({"name": name, "state": state, "detail": "Bash x", "at": at, "since": at}, f)

    def progress(self, name):
        return json.load(open(os.path.join(self.e.dir, "state", "agentic", "progress", name + ".json")))

    def lines(self):
        try:
            with open(self.added) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def age_screens(self, sec):
        watch = os.path.join(self.e.dir, "state", "agentic", "watch")
        for f in os.listdir(watch):
            with open(os.path.join(watch, f)) as fh:
                w = json.load(fh)
            if "fp_at" in w:
                w["fp_at"] -= sec
            with open(os.path.join(watch, f), "w") as fh:
                json.dump(w, fh)

    @staticmethod
    def api_error(sec, text="API Error: Connection lost mid-response. The response above may be incomplete.",
                  error="server_error"):
        return {"type": "assistant", "uuid": f"e{sec}", "timestamp": iso(sec), "isApiErrorMessage": True,
                "error": error, "message": {"content": [{"type": "text", "text": text}]}}

    def round(self, name, asked_sec, needs="2 questions"):
        asked = datetime.fromtimestamp(T0 + asked_sec).isoformat(timespec="seconds")
        with open(os.path.join(self.e.threads, name + ".questions.json"), "w") as f:
            json.dump({"thread": name, "round": "r1", "asked": asked, "questions": ROUND["questions"]}, f)
        path = os.path.join(self.e.threads, name + ".md")
        text = open(path).read().replace("status: running\n", f"status: running\nneeds: {needs}\n", 1)
        with open(path, "w") as f:
            f.write(text)

    SAFE = "API Error: Opus's safeguards flagged this message for a demo topic."

    def test_an_api_error_at_the_prompt_is_stuck_with_one_line(self):
        self.threads([("lost", "1/6 next", "idle"), ("limit", "2/6 next", "idle"), ("esc", "2/6 next", "idle")])
        for n in ("lost", "limit", "esc"):
            self.set_progress(n, "working")
        self.e.transcript("s-lost", [dict(prompt(0), uuid="p0"), self.api_error(60, self.SAFE)])
        self.e.transcript("s-limit", [dict(prompt(0), uuid="p0"),
                                      self.api_error(60, "You've hit your limit · resets 4pm", "rate_limit")])
        self.e.transcript("s-esc", [dict(prompt(0), uuid="p0"), dict(answer(60), uuid="a1")])
        self.screen(0, "  ⎿  API Error: demo", *self.FOOT)
        self.screen(1, "  ⎿  You've hit your limit · resets 4pm", *self.FOOT)
        self.screen(2, "  ⎿  Interrupted · What should Claude do instead?", *self.FOOT)
        self.e.run("watch")
        p = self.progress("lost")
        self.assertEqual((p["state"], p["signal"]), ("stuck", "api error"))
        self.assertIn("safeguards flagged", p["detail"])
        self.assertEqual(len(self.lines()), 1)
        self.assertIn("add --wake stuck thread 'lost' stuck: its turn stopped on an API error at ", self.lines()[0])
        self.assertIn("thread send lost", self.lines()[0])
        self.assertEqual(self.progress("limit")["state"], "idle")      # the budget rules handle a limit
        self.assertEqual(self.progress("esc")["state"], "idle")        # the owner's Esc: no line, as before
        self.e.run("watch")
        self.assertEqual(len(self.lines()), 1)                          # told once
        self.assertIn("lost stuck", self.e.run("progress", "--brief"))
        bar = {p["name"]: p for p in json.load(open(os.path.join(self.e.dir, "cache", "agentic-threads.json")))}
        self.assertEqual(bar["lost"]["state"], "stuck")
        stops = [json.loads(l) for l in open(self.e.log) if '"stop"' in l]
        self.assertIn(("lost", "stuck"), [(e["thread"], e["label"]) for e in stops])

    def test_an_api_error_with_background_work_left_is_stuck_too(self):
        self.threads([("lost", "1/6 next", "idle")])
        self.set_progress("lost", "working")
        self.e.transcript("s-lost", [dict(prompt(0), uuid="p0"), self.api_error(60, self.SAFE)])
        self.screen(0, "  ⎿  API Error: demo", *self.FOOT[:3],
                    "  ⏵⏵ auto mode on · 2 background agents")
        self.e.run("watch")
        self.assertEqual(self.progress("lost")["state"], "stuck")
        self.assertEqual(len(self.lines()), 1)

    def test_a_moving_token_count_is_progress_a_frozen_one_is_stuck(self):
        self.threads([("think", "1/3 x", "busy"), ("dead", "1/3 x", "busy")])
        for i in (0, 1):
            self.screen(i, "✻ Flibbertigibbeting… (1m 23s · ↓ 6.8k tokens)", *self.RUNNING)
        self.e.run("watch")
        self.age_screens(660)
        self.screen(0, "✻ Flibbertigibbeting… (12m 40s · ↓ 9.1k tokens)", *self.RUNNING)
        self.screen(1, "✻ Flibbertigibbeting… (12m 40s · ↓ 6.8k tokens)", *self.RUNNING)
        self.e.run("watch")
        lines = self.lines()
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("'dead' stuck? nothing new for 11 min mid-turn: token count ↓ 6.8k tokens", lines[0])
        p = self.progress("dead")
        self.assertEqual((p["state"], p["signal"]), ("stuck", "quiet"))
        self.assertFalse(os.path.exists(os.path.join(self.e.dir, "state", "agentic", "progress", "think.json")))
        self.assertIn("dead stuck", self.e.run("progress", "--brief"))
        self.age_screens(660)
        self.e.run("watch")
        self.assertEqual(sum("'dead'" in l for l in self.lines()), 1)  # one line per quiet spell

    def open_rounds(self, *names):
        return [n for n in names if json.loads(self.e.run("questions", n, "--json"))["round"]]

    def test_a_round_stays_open_whatever_the_thread_gets_and_a_working_thread_is_watched(self):
        # 2026-12-22: another thread's report woke the asker and closed the round while the owner was answering it
        self.threads([("peer", "1/6 x", "busy"), ("main", "1/6 x", "idle"), ("notice", "1/6 x", "idle"),
                      ("waits", "1/6 x", "idle")])
        names = ("peer", "main", "notice", "waits")
        for n in names:
            self.round(n, 100)
        self.set_progress("peer", "working")
        self.screen(0, "✻ Working… (3m 2s · ↓ 1.2k tokens)", *self.RUNNING)
        for n in names[1:]:
            self.set_progress(n, "needs you")
        for n, text, kind in (("peer", "Another thread: step 33 is landed", "peer"),
                              ("main", "From the main chat: new work", "human"),
                              ("notice", "<task-notification> done", "task-notification")):
            self.e.transcript("s-" + n, [prompt(0), answer(90), dict(prompt(200, text), origin={"kind": kind})])
        self.e.transcript("s-waits", [prompt(0), answer(90)])
        self.assertEqual(self.stalled_after_ten_minutes(), ["peer"])          # at work on something else: watched
        self.assertEqual(self.open_rounds(*names), list(names))
        for n in names:
            self.assertIn("needs: 2 questions", open(os.path.join(self.e.threads, n + ".md")).read())
        self.assertEqual(self.e.run("signal", "main").split("\t")[0], "questions")

    def test_a_stop_after_other_work_tells_how_it_ended_and_the_round_stays_open(self):
        for name, step, later, lines in (
                ("alpha", "6/6", True, ["add --wake done thread 'alpha': done 6/6 with its other work; its 2 questions "
                                        "(round r1) are still open"]),
                ("beta", "6/6", False, []),                        # the turn that asked: the round's line is enough
                ("gamma", "3/6", True, ["add paused 3/6 thread 'gamma': paused 3/6 with its other work; its 2 "
                                        "questions (round r1) are still open"])):
            with self.subTest(name):
                if os.path.exists(self.added):
                    os.remove(self.added)
                self.threads([(name, step + " x", "idle")])
                self.round(name, 100)
                p = os.path.join(self.e.threads, name + ".questions.json")
                r = json.load(open(p))
                with open(p, "w") as f:
                    json.dump(dict(r, notified="2026-01-05T11:02:00"), f)
                self.e.transcript("s-" + name, [prompt(0), answer(90)] +
                                  ([prompt(200, "From the main chat: also do this"), answer(400, "Done.")] if later else []))
                tp = os.path.join(self.e.projects, f"s-{name}.jsonl")
                out = self.e.run("signal", name, "--transcript", tp).split("\t")
                self.assertEqual((out[0], out[2].strip()), ("questions", "notified"))
                self.assertEqual(self.lines() if os.path.exists(self.added) else [], lines)
                self.assertEqual(self.open_rounds(name), [name])

    def test_withdraw_closes_a_round_and_tells_the_main_chat(self):
        self.threads([("demo", "6/6 finished", "idle")])
        self.round("demo", 100)
        p = os.path.join(self.e.threads, "demo.questions.json")
        r = json.load(open(p))
        with open(p, "w") as f:
            json.dump(dict(r, notified="2026-01-05T11:02:00"), f)
        self.e.transcript("s-demo", [prompt(0), answer(90), prompt(200, "Owner's answer: A"), answer(400, "Done.")])
        self.assertEqual(self.e.run("signal", "demo").split("\t")[0], "questions")
        self.set_progress("demo", "needs you")
        prog = os.path.join(self.e.dir, "state", "agentic", "progress", "demo.json")
        with open(prog, "w") as f:
            json.dump({"name": "demo", "state": "needs you", "detail": "2 questions", "signal": "questions", "at": 1}, f)
        self.e.run("withdraw", "demo")
        self.assertEqual((self.progress("demo")["state"], self.progress("demo")["signal"]), ("idle", "done"))
        self.assertEqual(self.open_rounds("demo"), [])
        self.assertNotIn("needs:", open(os.path.join(self.e.threads, "demo.md")).read())
        self.assertEqual(self.e.run("signal", "demo").split("\t")[0], "done")
        self.assertEqual(self.lines(), ["add info thread 'demo': its question round r1 was withdrawn: don't ask it any more"])
        again = subprocess.run([sys.executable, THREAD, "withdraw", "demo"], capture_output=True, text=True,
                               env=self.e.env)
        self.assertIn("no open round", again.stderr)


class InboxRetryTest(WatchBase):
    def test_watch_flushes_the_inbox_once_a_held_back_wake_may_go(self):
        """consult 2026-12-01: a wake the wake limit held back waited for the main chat's next stop."""
        self.threads([("demo", "1/3 working", "idle")])
        retry = os.path.join(self.e.dir, "state", "agentic", "inbox.retry")
        os.makedirs(os.path.dirname(retry), exist_ok=True)
        with open(retry, "w") as f:
            f.write(f"{time.time() + 300:.0f}\n")
        self.e.run("watch")
        self.assertFalse(os.path.exists(self.added))                 # not yet: the limit still holds
        with open(retry, "w") as f:
            f.write(f"{time.time() - 1:.0f}\n")
        self.e.run("watch")
        with open(self.added) as f:
            self.assertEqual(f.read(), "flush\n")


class RoomTest(WatchBase):
    """A start with MAX_RUNNING threads running stops an idle one: finished first, then the one quiet for longest,
    never one the owner wrote to in the last hour."""

    def setUp(self):
        super().setUp()
        with open(os.path.join(self.bin, "tmux"), "w") as f:                        # /exit closes the window
            f.write("#!/bin/sh\n"
                    f'[ "$1" = list-windows ] && cat {self.wins}\n'
                    f'[ "$1" = send-keys ] && grep -v "\t$3\t" {self.wins} > {self.wins}.n; '
                    f'[ "$1" = send-keys ] && mv {self.wins}.n {self.wins}\n'
                    f'[ "$1" = capture-pane ] || exit 0\nfor pane; do :; done\n'
                    f'cat {self.e.dir}/screen-"${{pane#%}}" 2>/dev/null || printf "done.\\n❯ \\n"\n'
                    "exit 0\n")
        self.now = time.time() - T0

    def eight(self, special):
        """Eight running threads: the special ones (name: progress, state) and working ones around them."""
        rows = [(n, prog, st) for n, (prog, st) in special.items()]
        self.threads(rows + [(f"busy{i}", "1/3 x", "busy") for i in range(8 - len(rows))])

    def talk(self, name, *minutes, answer_at=None, then=()):
        """A thread's transcript: prompts the owner typed so many minutes ago, each answered a minute later."""
        es = []
        for m in minutes:
            es += [dict(prompt(self.now - m * 60, "and this?"), promptSource="typed"), answer(self.now - m * 60 + 60)]
        self.e.transcript("s-" + name, es + ([answer(self.now - answer_at * 60)] if answer_at else []) + list(then))

    def field(self, name, line):
        p = os.path.join(self.e.threads, name + ".md")
        with open(p) as f:
            text = f.read()
        with open(p, "w") as f:
            f.write(text.replace("model: opus", "model: opus\n" + line))

    def start(self, **env):
        return subprocess.run([sys.executable, THREAD, "start", "extra", self.e.dir, "haiku", "--", "test it"],
                              capture_output=True, text=True, env={**self.e.env, **env})

    def stopped(self):
        return sorted(f[:-3] for f in os.listdir(self.e.threads) if f.endswith(".md")
                      and "\nstatus: stopped\n" in open(os.path.join(self.e.threads, f)).read())

    def inbox(self):
        try:
            return open(self.added).read()
        except OSError:
            return ""

    def test_a_chatty_thread_with_an_old_state_file_stays_the_finished_one_goes(self):
        # 2026-12-21 23:59: the chat's state file was the oldest, its last answer minutes old.
        self.eight({"chatty": ("", "idle"), "ready": ("6/6 done", "idle")})
        self.talk("chatty", 90, 6)
        self.talk("ready", answer_at=25)
        p = os.path.join(self.e.threads, "ready.md")
        text = open(p).read().replace("updated: 2026-01-05 11:00", "updated: 2026-12-21 23:35")
        open(p, "w").write(text)
        r = self.start()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.stopped(), ["ready"])
        self.assertIn("add --wake info thread 'ready' was stopped to make room for 'extra' (finished); `thread resume ready`",
                      self.inbox())

    def test_a_finished_one_goes_first_even_when_it_was_active_last(self):
        self.eight({"quiet": ("1/3 x", "idle"), "ready": ("3/3 done", "idle"), "standing": ("3/3 done", "idle")})
        self.field("standing", "profile: demo")                          # a standing thread is never "finished"
        self.talk("quiet", 300)
        self.talk("standing", 400)
        self.talk("ready", answer_at=5)
        self.assertEqual(self.start().returncode, 0)
        self.assertEqual(self.stopped(), ["ready"])

    def test_every_way_the_owner_writes_keeps_a_thread(self):
        typed = dict(promptSource="typed", origin={"kind": "human"})
        ago = self.now - 300
        ways = {
            "path": [dict(prompt(ago, "/tmp/demo/shot.png what is wrong here?"), **typed)],
            "pasted": [dict(prompt(ago, "<pasted_content id=\"a1\">\nerror\n</pasted_content>"), **typed)],
            "image": [dict(prompt(ago, "[Image #1] and this?"), **typed)],
            "midturn": [{"type": "attachment", "timestamp": iso(ago), "attachment": {
                "type": "queued_command", "prompt": "one more thing", "origin": {"kind": "human"}}}],
            "after": [dict(prompt(ago, "Answers from the owner: A"), **typed), dict(prompt(ago + 60, "and this?"), **typed)],
            "resumed": [dict(prompt(ago, "carry on with the list"), **typed), dict(prompt(ago + 60, "and this?"), **typed)],
        }
        code = {"brief": [dict(prompt(ago, "Goal: build it"), **typed)], "sent": [dict(prompt(ago, "next job"), **typed)],
                "round": [dict(prompt(ago, "Answers from the owner: A"), **typed)]}      # answered elsewhere
        for n, es in {**ways, **code}.items():
            self.e.transcript("s-" + n, es + [answer(ago + 90)])
        self.e.events([{"ts": ago - 1, "thread": n, "event": "resume"} for n in ("resumed", "brief")])
        d = os.path.join(self.e.dir, "state", "agentic", "typed")
        os.makedirs(d)
        for n in ("after", "sent", "round"):
            with open(os.path.join(d, n + ".json"), "w") as f:
                json.dump([T0 + ago], f)
        self.eight({n: ("3/3 done", "idle") for n in ways})
        r = self.start()
        self.assertNotEqual(r.returncode, 0)
        for n in ways:
            self.assertIn(n + " (", r.stderr)
        for n in code:                                                    # what code typed keeps none
            self.eight({n: ("3/3 done", "idle"), **{w: ("3/3 done", "idle") for w in ways}})
            r = self.start()
            self.assertEqual((r.returncode, self.stopped()), (0, [n]), r.stderr)
            for left in (n, "extra"):
                os.remove(os.path.join(self.e.threads, left + ".md"))

    def test_a_silent_thread_shows_nothing_but_its_name(self):
        self.eight({"secret": ("1/3 x", "idle")})
        self.field("secret", "report: none")
        self.talk("secret", 10)
        r = self.start()
        self.assertIn("in the last 60 min: secret. ", r.stderr)
        self.assertIn("only with the owner's yes", r.stderr)
        self.talk("secret", 300)
        r = self.start()
        self.assertIn("Stopping 'secret' to stay", r.stdout)
        self.assertIn("'secret' was stopped to make room for 'extra'; `thread resume secret`", self.inbox())

    def test_typed_text_and_a_bare_run_are_left_alone(self):
        self.eight({"typing": ("3/3 done", "idle"), "plain": ("3/3 done", "idle")})
        self.field("plain", "origin: bare")
        for n in ("typing", "plain"):
            self.talk(n, 300)
        with open(os.path.join(self.e.dir, "screen-0"), "w") as f:
            f.write("done.\n❯ half a sentence\n")
        r = self.start()
        self.assertIn("8 threads run (at most 8) and none can be stopped to make room", r.stderr)
        self.assertEqual(self.stopped(), [])

    def test_with_too_few_to_stop_none_is_stopped(self):
        self.eight({"quiet": ("1/3 x", "idle")})
        with open(self.agents) as f:
            ag = json.load(f)
        with open(self.agents, "w") as f:
            json.dump(ag + [{"sessionId": "s-ninth", "state": "busy"}], f)
        self.e.state("ninth", "s-ninth")
        self.talk("quiet", 300)
        r = self.start()
        self.assertIn("only 1 of the 2 that would have to go can be stopped", r.stderr)
        self.assertIn("Free to stop: quiet.", r.stderr)
        self.assertEqual(self.stopped(), [])

    def test_without_a_finished_one_the_quietest_goes_by_its_transcript(self):
        self.eight({"quiet": ("1/3 x", "idle"), "later": ("1/3 x", "idle"), "asked": ("3/3 done", "idle")})
        self.talk("quiet", 300)
        self.talk("later", 400, answer_at=80)                            # its own answer counts as well
        self.talk("asked", 30)                                           # finished, but the owner just wrote there
        r = self.start(AGENTIC_ROLE="main")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.stopped(), ["quiet"])
        self.assertIn("add info thread 'quiet' was stopped", self.inbox())       # the main chat's own start: no wake

    def test_only_threads_the_owner_wrote_to_are_left_the_start_refuses_and_names_them(self):
        self.eight({"chatty": ("", "idle"), "ready": ("3/3 done", "idle"), "dialog": ("1/3 x", "idle")})
        self.talk("chatty", 59, then=[bash(self.now - 3000, f"b{i}", "ls") for i in range(500)])    # far up
        self.talk("ready", 5)
        self.talk("dialog", 200, then=[dict(result(self.now - 600, "q", "A"), toolUseResult={"answers": {"Which?": "A"}})])
        r = self.start()
        self.assertNotEqual(r.returncode, 0)
        for n in ("chatty", "ready", "dialog"):
            self.assertRegex(r.stderr, n + r" \(\d\d:\d\d\)")
        self.assertIn("thread stop <name>", r.stderr)
        self.assertEqual((self.stopped(), self.inbox()), ([], ""))
        self.assertFalse(os.path.exists(os.path.join(self.e.threads, "extra.md")))
        self.talk("chatty", 61)
        self.assertEqual(self.start().returncode, 0)
        self.assertEqual(self.stopped(), ["chatty"])

    def test_a_thread_the_owner_talks_to_goes_last(self):
        # 2026-12-26: 6/6 between the owner's messages, so it was "finished" and the first to be stopped for room.
        self.eight({"chatty": ("6/6 done", "idle"), "halfway": ("2/6 x", "idle")})
        self.talk("chatty", 200)
        self.talk("halfway", answer_at=5)
        self.assertIn("the last to be stopped", self.e.run("talk", "chatty"))
        self.e.run("step", "chatty", "6/6", "done")                                 # the mark outlives a rewrite
        r = self.start()
        self.assertEqual((r.returncode, self.stopped()), (0, ["halfway"]), r.stderr)
        os.remove(os.path.join(self.e.threads, "extra.md"))
        self.eight({"chatty": ("6/6 done", "idle")})                                # nobody else can go: then it does
        self.e.run("talk", "chatty")
        self.talk("chatty", 200)
        r = self.start()
        self.assertIn("chatty", self.stopped(), r.stderr)
        self.assertIn("'chatty' was stopped to make room for 'extra' (the owner talks to it", self.inbox())
        self.e.run("talk", "chatty", "off")
        self.assertNotIn("talk:", open(os.path.join(self.e.threads, "chatty.md")).read())

    def test_a_thread_whose_reviewer_still_runs_and_the_ones_that_stay_open_are_no_finished_ones(self):
        self.eight({"reviewed": ("3/3 done", "idle"), "fixes": ("3/3 done", "idle"), "quiet": ("1/3 x", "idle")})
        for n, m in (("reviewed", 600), ("fixes", 100), ("quiet", 200)):
            self.talk(n, answer_at=m)
        d = os.path.join(self.e.dir, "state", "agentic", "progress")
        os.makedirs(d)
        with open(os.path.join(d, "reviewed.json"), "w") as f:
            json.dump({"name": "reviewed", "state": "working", "detail": "in the background: 1 subagent", "at": 1}, f)
        self.assertEqual(self.start().returncode, 0)
        self.assertEqual(self.stopped(), ["quiet"])


class StateFileTest(WatchBase):
    """Two programs change one state file (2026-12-26: `thread stop` read it, waited seconds for the window to close and
    wrote the old text back; parallel commands took each other's temp file away)."""

    def test_what_the_thread_writes_while_it_is_stopped_stays(self):
        self.threads([("demo", "1/3 asking", "idle")])
        st = os.path.join(self.e.threads, "demo.md")
        with open(os.path.join(self.bin, "tmux"), "w") as f:            # /exit: its last write, then the window closes
            f.write(f"""#!/bin/sh
[ "$1" = list-windows ] && cat {self.wins}
if [ "$1" = send-keys ]; then
  sed -i 's|^progress: .*|progress: 2/3 the last step|; s|^demo$|demo\\n\\n## Now\\nthe last note|' {st}
  : > {self.wins}
fi
[ "$1" = capture-pane ] && printf "done.\\n❯ \\n"
exit 0
""")
        self.e.run("stop", "demo")
        with open(st) as f:
            text = f.read()
        self.assertIn("status: stopped", text)
        self.assertIn("progress: 2/3 the last step", text)
        self.assertIn("## Now\nthe last note", text)

    def test_commands_at_the_same_moment_all_count(self):
        self.threads([("demo", "1/3 asking", "idle")])
        env = dict(self.e.env, AGENTIC_THREAD="")
        for k in range(4):
            ps = [subprocess.Popen([sys.executable, THREAD, *a], env=env, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.PIPE, text=True)
                  for a in (["step", "demo", f"2/{k + 3}", "next"], ["talk", "demo", "off" if k % 2 else "on"],
                            ["needs", "demo", f"sign form {k}"]) for _ in range(3)]
            errs = [p.communicate()[1] for p in ps]
            self.assertEqual([e for e in errs if e], [])
            with open(os.path.join(self.e.threads, "demo.md")) as f:
                text = f.read()
            self.assertIn(f"progress: 2/{k + 3} next", text)
            self.assertIn(f"needs: sign form {k}\n", text)
            self.assertEqual(text.count(f"- sign form {k}\n"), 1, text)
            self.assertEqual("talk: yes" in text, k % 2 == 0)


class SettleTest(WatchBase):
    """A turn the owner ended with Esc runs no Stop hook: its progress said 'working' until something else wrote
    to it (2026-11-26). The screen decides: no running turn and no background work is a stop."""

    FOOT = ("─" * 40, "❯ ", "─" * 40, "  Opus 5.5 · context 7%")

    def screen(self, i, *lines):
        with open(os.path.join(self.e.dir, f"screen-{i}"), "w") as f:
            f.write("\n".join(lines) + "\n")

    def working(self, name, at):
        d = os.path.join(self.e.dir, "state", "agentic", "progress")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name + ".json"), "w") as f:
            json.dump({"name": name, "state": "working", "detail": "Bash wh watches", "at": at, "since": at}, f)

    def progress(self, name):
        return json.load(open(os.path.join(self.e.dir, "state", "agentic", "progress", name + ".json")))

    def test_an_interrupted_turn_is_paused_and_nothing_else_changes(self):
        names = ["inter", "ended", "running", "bg", "dialog", "fresh"]
        self.threads([(n, "4/6 next" if n != "ended" else "6/6 done", "busy") for n in names])
        old = int(time.time()) - 120
        for n in names:
            self.working(n, old if n != "fresh" else int(time.time()))
        self.screen(0, "● Reading the watches", "  ⎿  Interrupted · What should Claude do instead?", *self.FOOT)
        self.screen(1, "● All six steps are done.", *self.FOOT)
        self.screen(2, "✶ Thinking… (2m)", *self.FOOT[:3], "  ⏵⏵ auto mode on · esc to interrupt")
        self.screen(3, "● Waiting for the render.", *self.FOOT[:3], "  ⏵⏵ auto mode on · 1 shell · ↓ to manage")
        self.screen(4, "Continue the test?", "❯ 1. Yes", "  2. No", "Enter to select · ↑/↓ to navigate · Esc to cancel")
        self.screen(5, "● Interrupted earlier", *self.FOOT)
        rows = {r["name"]: r for r in json.loads(self.e.run("list", "--json"))}
        self.assertEqual({n: rows[n]["state"] for n in names},
                         {"inter": "idle", "ended": "idle", "running": "working", "bg": "working",
                          "dialog": "working", "fresh": "working"})
        p = self.progress("inter")
        self.assertEqual((p["state"], p["detail"], p["signal"]), ("idle", "interrupted", "paused 4/6"))
        self.assertEqual(self.progress("ended")["signal"], "done")
        for n in ("running", "bg", "dialog", "fresh"):
            self.assertEqual(self.progress(n)["state"], "working")
        brief = self.e.run("progress", "--brief")
        self.assertIn("inter idle", brief)
        self.assertNotIn("inter working", brief)
        bar = {p["name"]: p for p in json.load(open(os.path.join(self.e.dir, "cache", "agentic-threads.json")))}
        self.assertEqual(bar["inter"]["state"], "idle")
        self.assertFalse(os.path.exists(self.added))                    # the owner stopped it: no inbox line
        stops = [json.loads(l) for l in open(self.e.log) if '"stop"' in l]
        self.assertEqual(sorted((e["thread"], e["label"], e.get("by")) for e in stops),
                         [("ended", "done", "ended"), ("inter", "paused", "interrupted")])
        self.e.run("list", "--json")                                    # settled once: no second stop
        self.assertEqual(sum(1 for l in open(self.e.log) if '"stop"' in l), 2)


@unittest.skipUnless(shutil.which("tmux"), "no tmux")
class SplitWindowTest(unittest.TestCase):
    """A thread's window that somebody split, on a tmux server of its own (its socket lies in the throwaway home).
    2026-12-26: after /exit only the split's shell was left; the thread stayed "starting" and kept its place."""

    def setUp(self):
        self.e = Env()
        self.e.env.pop("TMUX", None)
        self.e.env.pop("TMUX_PANE", None)
        self.e.env.update(TMUX_TMPDIR=self.e.dir, SHELL="/bin/sh")
        local = os.path.join(self.e.dir, ".local", "bin")
        os.makedirs(local)
        for name, body in (("claude", '[ "$1" = agents ] && { echo "[]"; exit; }\n'
                                      'while printf "\\342\\235\\257 "; read -r l; do [ "$l" = /exit ] && exit; done'),
                           ("inbox", "exit 0")):
            with open(os.path.join(local, name), "w") as f:
                f.write("#!/bin/sh\n" + body + "\n")
            os.chmod(os.path.join(local, name), 0o755)
        self.addCleanup(self.e.close)
        self.addCleanup(self.tmux, "kill-server")
        self.tmux("-f", "/dev/null", "new-session", "-d", "-s", "main", "-x", "120", "-y", "40", "sleep 300")
        self.e.state("demo", "s-demo", status="stopped")
        self.e.run("resume", "demo")
        self.own = self.panes()[0]
        self.wait(lambda: "❯" in self.tmux("capture-pane", "-p", "-t", self.own))
        self.shell = self.tmux("split-window", "-P", "-F", "#{pane_id}", "-t", self.own, "sleep 300").strip()

    def tmux(self, *args):
        return subprocess.run(["tmux", *args], capture_output=True, text=True, env=self.e.env).stdout

    def panes(self):
        return self.tmux("list-panes", "-t", "=main:demo", "-F", "#{pane_id}").split()

    def wait(self, ready):
        for _ in range(50):
            if ready():
                return
            time.sleep(0.1)
        self.fail("tmux took over 5 s")

    def row(self):
        return [t["state"] for t in json.loads(self.e.run("list", "--json")) if t["name"] == "demo"]

    def test_the_shell_left_after_a_stop_takes_no_place(self):
        self.tmux("select-pane", "-t", self.own)
        self.e.run("stop", "demo")
        self.assertEqual(self.row(), ["stopped"])

    def test_stop_types_into_the_threads_own_pane_and_frees_its_place(self):
        self.assertEqual(self.row(), ["starting"])                   # no session in `claude agents` here
        self.assertNotIn("not stopping", self.e.run("stop", "demo"))  # the split's shell is the active pane
        self.assertEqual(self.row(), ["stopped"])
        every = self.tmux("list-panes", "-s", "-t", "=main", "-F", "#{pane_id} #{automatic-rename}").splitlines()
        self.assertNotIn(self.own, [l.split()[0] for l in every])
        self.assertIn(self.shell + " 1", every)                      # the shell goes on, in a plain window

    def test_a_thread_whose_claude_ended_beside_a_split_can_start_again(self):
        self.tmux("send-keys", "-t", self.own, "/exit", "Enter")
        self.wait(lambda: self.own not in self.tmux("list-panes", "-s", "-t", "=main", "-F", "#{pane_id}").split())
        self.assertEqual(self.row(), ["left open"])
        self.e.run("resume", "demo")
        self.assertEqual(self.row(), ["starting"])
        self.assertNotIn(self.shell, self.panes())                   # a window of its own, the only one of that name


class RetireTest(WatchBase):
    """`thread watch` stops and archives a finished thread: done, card written, idle 30 min."""

    def setUp(self):
        super().setUp()
        tm = os.path.join(self.bin, "tmux")
        with open(tm, "w") as f:                    # /exit closes the window; list-clients: panes on screen
            f.write("#!/bin/sh\n"
                    f'[ "$1" = list-windows ] && cat {self.wins}\n'
                    f'[ "$1" = list-clients ] && cat {self.e.dir}/clients 2>/dev/null\n'
                    f'[ "$4" = /exit ] && grep -v "\t$3\t" {self.wins} > {self.wins}.n; '
                    f'[ "$4" = /exit ] && mv {self.wins}.n {self.wins}\n'
                    f'[ "$1" = capture-pane ] && echo "done." && echo "❯ "\n'
                    "exit 0\n")
        self.cards = os.path.join(self.e.dir, "Notes", "Results")
        os.makedirs(self.cards)

    def finished(self, name, stop_ts=0, card=True, label="done", progress="3/3 done"):
        self.e.state(name, "s-" + name, progress=progress)
        if card:
            with open(os.path.join(self.cards, f"2026-01-05-{name}.md"), "w") as f:
                f.write(f"---\ntype: result\nthread: {name}\nsession: s-{name}\n---\n")
        return {"ts": stop_ts, "thread": name, "session": "s-" + name, "event": "stop", "label": label}

    def status(self, name):
        return re.search(r"^status: (\S+)", open(os.path.join(self.e.threads, name + ".md")).read(), re.M).group(1)

    def test_only_a_finished_thread_with_a_card_idle_30_min_is_archived(self):
        names = ["old", "nocard", "paused", "misc", "fixes", "recent", "shown", "working"]
        self.threads([(n, "3/3 done", "busy" if n == "working" else "idle") for n in names])
        ev = [self.finished("old"), self.finished("nocard", card=False),
              self.finished("paused", label="paused", progress="2/3 x"), self.finished("misc"),
              self.finished("fixes"), self.finished("shown"), self.finished("working")]
        self.e.events(ev)
        with open(self.e.log, "a") as f:                                  # done 5 min ago
            f.write(json.dumps(dict(self.finished("recent"), ts=time.time() - 300)) + "\n")
        with open(os.path.join(self.e.dir, "clients"), "w") as f:
            f.write("%6\n")                                              # the owner looks at 'shown'
        self.e.run("watch")
        self.assertEqual([n for n in names if self.status(n) == "archived"], ["old"])
        self.assertEqual(open(self.added).read().count("archived thread 'old': finished"), 1)
        listed = [l.split()[0] for l in self.e.run("list").splitlines()]
        self.assertNotIn("old", listed)
        self.assertIn("old", [l.split()[0] for l in self.e.run("list", "--all").splitlines()])

    def test_a_thread_the_owner_talks_to_is_archived_only_after_twelve_quiet_hours(self):
        self.threads([(n, "3/3 done", "idle") for n in ("lunch", "yesterday", "plain")])
        ev = [dict(self.finished(n), ts=time.time() - T0 - h * 3600) for n, h in (("lunch", 3), ("yesterday", 13), ("plain", 3))]
        self.e.events(ev)
        for n in ("lunch", "yesterday"):
            self.e.run("talk", n)
        self.e.run("watch")
        self.assertEqual({n: self.status(n) for n in ("lunch", "yesterday", "plain")},
                         {"lunch": "running", "yesterday": "archived", "plain": "archived"})
        self.assertIn("'yesterday': finished and idle for 12 h", open(self.added).read())

    def test_a_message_that_waits_for_the_reset_keeps_a_finished_thread(self):
        """Neither archived during the pause, nor in the watch run that has just continued it."""
        self.threads([(n, "3/3 done", "idle") for n in ("asked", "nothing")])
        now = time.time()
        self.e.events([dict(self.finished(n), ts=now - T0 - 5400) for n in ("asked", "nothing")])
        state = os.path.join(self.e.dir, "state", "agentic")
        os.makedirs(state, exist_ok=True)
        told = os.path.join(state, "budget-told.json")
        pause = {"caps": {"c1": {"threads": [], "paused": {n: now + 600 for n in ("asked", "nothing")}}},
                 "since": {n: now - 7200 for n in ("asked", "nothing")}}
        with open(told, "w") as f:
            json.dump(pause, f)
        for n, at in (("asked", 5500), ("nothing", 9000)):
            self.e.transcript("s-" + n, [prompt(now - T0 - at), answer(now - T0 - 5450)])
            tp = os.path.join(self.e.projects, f"s-{n}.jsonl")
            os.utime(tp, (now - 5400, now - 5400))
        self.e.run("watch")
        self.assertEqual((self.status("asked"), self.status("nothing")), ("running", "archived"))
        with open(told, "w") as f:                                         # the reset: continued, and left at work
            json.dump(dict(pause, caps={}, lifted={"asked": now - 1}), f)
        with open(os.path.join(state, "usage.log"), "w") as f:
            f.write(f"{now:.0f} 3 {now + 18000:.0f} 13 {now + 400000:.0f}\n")
        self.e.run("watch")
        self.assertEqual(self.status("asked"), "running")
        self.assertIn('"thread": "asked"', open(os.path.join(state, "budget.log")).read())      # it was continued

    def test_a_finished_thread_beside_a_split_that_is_on_screen_stays(self):
        self.threads([("shown", "3/3 done", "idle")])
        self.e.events([self.finished("shown")])
        tm = os.path.join(self.bin, "tmux")
        body = open(tm).read().replace("#!/bin/sh\n", '#!/bin/sh\n[ "$1" = list-clients ] && '
                                       '{ case "$3" in *P:*) echo "%0 %9";; *) echo "%9";; esac; exit; }\n', 1)
        with open(tm, "w") as f:
            f.write(body)                                                 # the client's active pane is the shell %9
        self.e.run("watch")
        self.assertEqual(self.status("shown"), "running")

    def test_a_finished_thread_left_open_is_archived_without_a_stop(self):
        self.threads([("live", "1/3 x", "busy")])
        self.e.events([self.finished("gone"), self.finished("gonepaused", label="paused", progress="1/3 x")])
        self.e.run("watch")                                               # 'gone' has no window and no session
        self.assertEqual((self.status("gone"), self.status("gonepaused")), ("archived", "running"))

    def profiled(self, name, report, archive):
        p = os.path.join(self.e.threads, name + ".md")
        text = open(p).read().replace("status: running\n",
                                      f"status: running\nprofile: {name}\nreport: {report}\narchive: {archive}\n")
        open(p, "w").write(text)

    def test_profile_threads_stay_unless_archive_auto_and_a_silent_one_needs_no_card(self):
        self.threads([(n, "3/3 done", "idle") for n in ("standing", "loud", "quiet")])
        self.e.events([self.finished("standing"), self.finished("loud"), self.finished("quiet", card=False)])
        self.profiled("standing", "normal", "never")
        self.profiled("loud", "normal", "auto")
        self.profiled("quiet", "none", "auto")
        self.e.run("watch")
        self.assertEqual([self.status(n) for n in ("standing", "loud", "quiet")], ["running", "archived", "archived"])
        added = open(self.added).read()
        self.assertIn("'loud'", added)
        self.assertNotIn("quiet", added)                                  # silent: no inbox line

    def test_a_later_event_after_done_keeps_it(self):
        self.threads([("again", "3/3 done", "idle")])
        self.e.events([self.finished("again"), {"ts": 50, "thread": "again", "session": "s-again", "event": "resume"}])
        self.e.run("watch")
        self.assertEqual(self.status("again"), "running")


class DurationsTest(unittest.TestCase):
    def setUp(self):
        self.e = Env()

    def tearDown(self):
        self.e.close()

    def test_work_leaves_out_waiting_and_counts_compaction_and_background_work(self):
        self.e.state("demo", "s1", status="stopped")
        self.e.transcript("s1", [
            prompt(0), answer(60),                                # 60 s work
            bash(70, "t1", "make"), result(370, "t1", "built"),   # 300 s tool run
            answer(400),                                          # turn ends, waits for the owner
            prompt(4000, "Answers from the owner: yes"),          # 3600 s waiting: left out
            answer(4030),
            {"type": "api-request", "timestamp": iso(9000)},      # bookkeeping written ahead: ignored
            {"type": "system", "subtype": "compact_boundary", "timestamp": iso(4150)},   # 120 s compacting
            {"type": "user", "isCompactSummary": True, "timestamp": iso(4100), "message": {"content": "summary"}},
            answer(4160),
            prompt(4400, "<task-notification> <task-id>a1</task-id> done"),   # background work: 240 s counted
            answer(4410),
        ])
        self.e.events([
            {"thread": "demo", "session": "s1", "event": "start", "ts": 0},
            {"thread": "demo", "session": "s1", "event": "step", "done": 0, "total": 4, "next": "a", "ts": 1},
            {"thread": "demo", "session": "s1", "event": "step", "done": 2, "total": 4, "next": "b", "ts": 380},
            {"thread": "demo", "session": "s1", "event": "stop", "label": "questions", "ts": 401},
            {"thread": "demo", "session": "s1", "event": "step", "done": 4, "total": 4, "next": "c", "ts": 4405},
            {"thread": "demo", "session": "s1", "event": "stop", "label": "done", "ts": 4410},
        ])
        d = self.e.durations()
        self.assertEqual(len(d["finished"]), 1)
        r = d["finished"][0]
        self.assertEqual(r["wall"], 4410)
        self.assertAlmostEqual(r["work"], 60 + 10 + 300 + 30 + 30 + 120 + 10 + 240 + 10, delta=0.01)
        self.assertEqual(r["n_steps"], 4)
        self.assertAlmostEqual(r["per_step"], r["work"] / 4 / 60)
        self.assertEqual(d["median"]["runs"], 1)
        # the step list: work since the line before
        self.assertEqual([round(s["work"]) for s in r["step_list"]], [0, 369, 420])

    def test_follow_up_run_starts_at_the_next_message_and_partial_runs_stay_out_of_medians(self):
        self.e.state("demo", "s1", status="running", progress="1/2 more")
        self.e.state("old", "s2", status="stopped")
        self.e.transcript("s1", [prompt(0), answer(100), prompt(1000, "one more thing"), answer(1300)])
        self.e.events([
            {"thread": "demo", "session": "s1", "event": "start", "ts": 0},
            {"thread": "demo", "session": "s1", "event": "step", "done": 3, "total": 3, "ts": 90},
            {"thread": "demo", "session": "s1", "event": "stop", "label": "done", "ts": 100},
            {"thread": "demo", "session": "s1", "event": "step", "done": 3, "total": 3, "ts": 200},   # again: ignored
            {"thread": "demo", "session": "s1", "event": "step", "done": 1, "total": 2, "ts": 1200},
            {"thread": "old", "session": "s2", "event": "step", "done": 1, "total": 2, "ts": 50},
            {"thread": "old", "session": "s2", "event": "step", "done": 2, "total": 2, "ts": 80},
        ])
        d = self.e.durations()
        fin = {(r["thread"], r["follow_up"], r["partial"]): r for r in d["finished"]}
        self.assertEqual(set(fin), {("demo", False, False), ("old", False, True)})
        self.assertEqual(fin[("demo", False, False)]["wall"], 100)
        self.assertEqual(d["median"]["runs"], 1)
        self.assertEqual(d["median"]["work"], 100)
        self.assertEqual(len(d["open"]), 1)
        op = d["open"][0]
        self.assertTrue(op["follow_up"])
        self.assertEqual(op["start"], T0 + 1000)                  # the message after the done, not the step
        self.assertEqual((op["done"], op["total"], op["n_steps"]), (1, 2, 2))   # a new plan: all its steps

    def test_a_follow_up_that_extends_the_plan_counts_only_the_new_steps(self):
        self.e.state("demo", "s1", status="stopped")
        self.e.events([
            {"thread": "demo", "session": "s1", "event": "start", "ts": 0},
            {"thread": "demo", "session": "s1", "event": "step", "done": 12, "total": 12, "ts": 50},
            {"thread": "demo", "session": "s1", "event": "step", "done": 13, "total": 14, "ts": 500},
            {"thread": "demo", "session": "s1", "event": "step", "done": 14, "total": 14, "ts": 600},
        ])
        runs = self.e.durations()["finished"]
        self.assertEqual([(r["follow_up"], r["n_steps"]) for r in runs], [(False, 12), (True, 2)])

    def test_text_output_and_a_name(self):
        self.e.state("demo", "s1", status="stopped")
        self.e.transcript("s1", [prompt(0), answer(600)])
        self.e.events([
            {"thread": "demo", "session": "s1", "event": "start", "ts": 0},
            {"thread": "demo", "session": "s1", "event": "step", "done": 0, "total": 2, "next": "reading", "ts": 1},
            {"thread": "demo", "session": "s1", "event": "step", "done": 2, "total": 2, "next": "done", "ts": 600},
        ])
        out = self.e.run("durations")
        self.assertIn("Medians over 1 finished run: work 10 min, wall 10 min, 2 steps, 5.0 min of work per step", out)
        out = self.e.run("durations", "demo")
        self.assertIn(" 2/2  work   10 min", out)
        self.assertIn("No thread events for nothing-here yet", self.e.run("durations", "nothing-here"))


# A stand-in tmux for `thread send`: the pane is a file with what is typed in its input line.
# NOSHOW: the screen never shows the typed text. DRAFT: something is typed there already.
# FAIL_AT=n: the n-th send-keys call fails. DIALOG_AFTER=n: from the n-th send-keys call on a dialog
# is on the screen instead of the input. RUNNING: a turn runs (spinner, "esc to interrupt") until Esc,
# and Enter then queues the text; STUCK: Esc does not end it; SHELLS: a background shell stays after Esc.
SEND_TMUX = r'''#!/usr/bin/env python3
import json, os, sys
d = os.environ["HOME"]; st = os.path.join(d, "pane.json")
s = json.load(open(st)) if os.path.exists(st) else {"typed": "", "sent": [], "keys": 0, "pieces": [],
                                                    "running": bool(os.environ.get("RUNNING")), "queued": [],
                                                    "esc": 0, "scrolled": bool(os.environ.get("SCROLLED"))}
a = sys.argv[1:]; rc = 0
if a[0] == "list-windows":
    print("demo\t2\t100\t%0\t0")
elif a[0] == "capture-pane":
    shown = "" if os.environ.get("NOSHOW") else s["typed"].replace("\n", "\n  ")
    if os.environ.get("DRAFT") and not s["keys"]:
        shown = "a draft"
    if s["keys"] >= int(os.environ.get("DIALOG_AFTER") or 10**9):
        print("Do you want to proceed?\n\u276f 1. Yes\n  2. No\n\nEsc to cancel")
    elif s["running"]:
        print("some output\n\u2722 Working\u2026 (7m 3s \u00b7 \u2193 1.2k tokens)\n\u276f " + shown
              + "\n  auto mode on \u00b7 esc to interrupt")
    else:
        print("some output\n" + ("  \u23bf  Interrupted \u00b7 What should Claude do instead?\n" if s["esc"] else "")
              + "\u276f " + shown + "\n  status line" + (" \u00b7 1 shell" if os.environ.get("SHELLS") else ""))
elif a[0] == "copy-mode" and "-q" in a:
    s["scrolled"] = False
elif a[0] == "send-keys" and s["scrolled"]:     # copy mode takes the keys for itself, and tmux says 0
    pass
elif a[0] == "send-keys":
    s["keys"] += 1
    if str(s["keys"]) == os.environ.get("FAIL_AT"):
        rc = 1
    elif "-l" in a:
        s["typed"] += a[-1]; s["pieces"].append(len(a[-1]))
    elif a[-1] == "Enter":
        (s["queued"] if s["running"] else s["sent"]).append(s["typed"]); s["typed"] = ""
    elif a[-1] == "Escape":
        s["esc"] += 1
        s["running"] = s["running"] and bool(os.environ.get("STUCK"))
        if os.environ.get("ESC_WRITES"):    # Claude Code's interrupt entry, appended to the transcript
            with open(os.environ["ESC_WRITES"], "a") as f:
                f.write(json.dumps({"type": "user", "message": {"content": [
                    {"type": "text", "text": "[Request interrupted by user for tool use]"}]}}) + "\n")
json.dump(s, open(st, "w")); sys.exit(rc)
'''


class SendTest(unittest.TestCase):
    """`thread send` against the stand-in tmux: what is typed, in which pieces, and what each failure leaves."""

    def setUp(self):
        self.e = Env()
        self.e.state("demo", "s-demo")
        stubbin = os.path.join(self.e.dir, "stubbin")
        os.makedirs(stubbin)
        with open(os.path.join(stubbin, "tmux"), "w") as f:
            f.write(SEND_TMUX)
        os.chmod(os.path.join(stubbin, "tmux"), 0o755)
        self.e.env["PATH"] = stubbin + os.pathsep + self.e.env["PATH"]

    def tearDown(self):
        self.e.close()

    def send(self, text, *flags, **env):
        """(exit code, the pane afterwards, stderr) of one `thread send demo <text>` on a fresh pane."""
        pane = os.path.join(self.e.dir, "pane.json")
        if os.path.exists(pane):
            os.remove(pane)
        r = subprocess.run([sys.executable, THREAD, "send", *flags, "demo", text], capture_output=True, text=True,
                           env=dict(self.e.env, **{k: str(v) for k, v in env.items()}))
        self.out = r.stdout
        try:
            with open(pane) as f:
                state = json.load(f)
        except OSError:
            state = {"typed": "", "sent": [], "keys": 0, "pieces": []}
        return r.returncode, state, r.stderr

    def test_a_short_line_is_one_piece_then_enter(self):
        code, p, _ = self.send("  hello   there ")
        self.assertEqual((code, p["sent"], p["pieces"], p["keys"]), (0, ["hello there"], [11], 2))
        typed = json.load(open(os.path.join(self.e.dir, "state", "agentic", "typed", "demo.json")))
        self.assertLess(abs(typed[-1] - time.time()), 30)              # its stop won't count it as the owner's
        code, p, _ = self.send("-x starts with a dash")
        self.assertEqual((code, p["sent"]), (0, ["-x starts with a dash"]))
        code, p, _ = self.send("x" * 300)
        self.assertEqual((code, p["pieces"]), (0, [300]))

    def test_a_window_left_scrolled_up_gets_the_message_too(self):
        """2026-12-26: `thread send` said sent, and tmux had taken every key for its copy mode."""
        code, p, _ = self.send("go on", SCROLLED=1)
        self.assertEqual((code, p["sent"]), (0, ["go on"]))

    def test_a_long_text_is_typed_in_pieces_and_arrives_whole(self):
        long = "".join(chr(97 + i % 26) for i in range(2000))
        code, p, _ = self.send(long)
        self.assertEqual((code, p["sent"], p["pieces"]), (0, [long], [300] * 6 + [200]))
        code, p, _ = self.send("x" * 301)
        self.assertEqual((code, p["pieces"], p["sent"]), (0, [300, 1], ["x" * 301]))
        umlauts = "äöü € " * 150
        code, p, _ = self.send(umlauts)
        self.assertEqual((code, p["sent"]), (0, [" ".join(umlauts.split())]))

    def test_several_lines_stay_one_message_and_no_key_but_the_line_feed_gets_through(self):
        code, p, _ = self.send("\n\none\r\ntwo\rthree\n  four\n\n")
        self.assertEqual((code, p["sent"]), (0, ["one\ntwo\nthree\n  four"]))   # a carriage return would be Enter
        code, p, _ = self.send("a\tb\x1bc\x03d\x7fe\nf")
        self.assertEqual((code, p["sent"]), (0, ["a    bcde\nf"]))                # a tab completes, an escape clears

    def test_a_draft_or_dialog_is_never_typed_over(self):
        code, p, err = self.send("hello", DRAFT=1)
        self.assertEqual((code, p["keys"]), (3, 0))
        self.assertIn("has text typed already", err)

    def test_a_failure_says_whether_the_text_is_in_the_input(self):
        code, p, _ = self.send("hello", FAIL_AT=1)                  # nothing typed: a plain failure
        self.assertEqual((code, p["typed"], p["sent"]), (1, "", []))
        long = "y" * 1000
        code, p, err = self.send(long, FAIL_AT=3)                   # half typed
        self.assertEqual((code, p["typed"], p["sent"]), (4, long[:600], []))
        self.assertIn("typed in the input of 'demo' but was not sent", err)
        code, p, _ = self.send("hello", FAIL_AT=2)                  # typed, Enter failed
        self.assertEqual((code, p["typed"], p["sent"]), (4, "hello", []))
        code, p, _ = self.send(long, NOSHOW=1)                      # never showed: no more keys, no blind Enter
        self.assertEqual((code, p["typed"], p["sent"]), (4, long[:300], []))

    def test_a_dialog_that_comes_up_while_typing_gets_no_more_keys_and_no_enter(self):
        long = "z" * 1500
        code, p, err = self.send(long, DIALOG_AFTER=2)
        self.assertEqual((code, p["keys"], p["sent"]), (4, 2, []))
        self.assertIn("but was not sent", err)
        code, p, _ = self.send("one\ntwo", DIALOG_AFTER=1)
        self.assertEqual((code, p["keys"], p["sent"]), (4, 1, []))

    def test_during_a_running_turn_it_queues_and_says_so_and_now_interrupts_first(self):
        """2026-11-26: a STOP to a thread inside a 7-minute retry loop only queued and arrived minutes late."""
        code, p, _ = self.send("stop the retries", RUNNING=1)
        self.assertEqual((code, p["queued"], p["sent"], p["esc"]), (0, ["stop the retries"], [], 0))
        self.assertIn("queued: 'demo' is in a running turn for 7m 3s", self.out)
        self.assertIn("--now", self.out)
        code, p, _ = self.send("stop the retries", "--now", RUNNING=1)
        self.assertEqual((code, p["sent"], p["queued"], p["esc"]), (0, ["stop the retries"], [], 1))
        self.assertIn("sent now: interrupted 'demo's running turn (7m 3s)", self.out)
        code, p, _ = self.send("stop", "--now", RUNNING=1, SHELLS=1)
        self.assertIn("1 shell it started in the background still run", self.out)
        code, p, _ = self.send("hello", "--now")                       # nothing running: no Esc, plain send
        self.assertEqual((code, p["sent"], p["esc"]), (0, ["hello"], 0))
        self.assertEqual(self.out, "")

    def test_now_trusts_the_transcript_when_a_queued_message_started_the_next_turn_at_once(self):
        """2026-12-04: Esc stopped a hung call, a message queued earlier began a turn at once; the pane still read
        "esc to interrupt" and --now typed nothing. The interrupt entry in the transcript says it stopped."""
        path = self.e.transcript("s-demo", [prompt(0)])
        code, p, err = self.send("stop", "--now", RUNNING=1, STUCK=1, ESC_WRITES=path)
        self.assertEqual((code, p["esc"], p["queued"]), (0, 1, ["stop"]), err)
        self.assertIn("waits behind their turn", self.out)
        code, p, err = self.send("stop", "--now", RUNNING=1, STUCK=1)   # the interrupt before does not count
        self.assertEqual((code, p["typed"], p["queued"]), (6, "", []))

    def test_now_never_presses_esc_twice_types_nothing_when_it_did_not_stop_and_spares_main(self):
        code, p, err = self.send("stop", "--now", RUNNING=1, STUCK=1)
        self.assertEqual((code, p["esc"], p["typed"], p["sent"], p["queued"]), (6, 1, "", [], []))
        self.assertIn("did not stop its turn", err)
        code, p, err = self.send("hello", "--now", RUNNING=1, DRAFT=1)  # a draft: no Esc either
        self.assertEqual((code, p["esc"], p["keys"]), (3, 0, 0))
        r = subprocess.run([sys.executable, THREAD, "send", "--now", "main", "hi"], capture_output=True, text=True,
                           env=self.e.env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("never interrupted", r.stderr)

    def test_a_session_is_named_in_front_of_its_text(self):
        """consult 2026-12-21: the reader and the week's numbers must not take a session's text for the owner's."""
        main = {"CLAUDECODE": 1, "AGENTIC_ROLE": "main"}                # what the main chat's shell really has
        thread = {"CLAUDECODE": 1, "AGENTIC_ROLE": "thread", "AGENTIC_THREAD": "other"}
        self.e.state("other", "s-other")
        sent = lambda text, **env: self.send(text, **env)[1]["sent"]
        self.assertEqual(sent("make the door wider", **main), ["From the main chat: make the door wider"])
        self.assertEqual(sent("make the door wider", **thread), ["other: make the door wider"])
        self.assertEqual(sent("make the door wider", AGENTIC_THREAD="other"), ["other: make the door wider"])
        self.assertEqual(sent("two\nlines", **main), ["From the main chat: two\nlines"])
        self.assertEqual(sent("make the door wider"), ["make the door wider"])      # the owner's terminal, the launcher
        # Left alone: a slash command, a line of code's, and a text that already says who sends it.
        for text in ("/compact", "[inbox, from code] demo line", "From the main chat: the door", "other: the door",
                     "main-chat: the door", "Note from the main chat: the door", "Owner, word for word: the door"):
            self.assertEqual(sent(text, **main), [text])
            self.assertEqual(sent(text, **thread), [text])
        self.assertEqual(sent("nobody: the door", **main), ["From the main chat: nobody: the door"])   # no such thread

    def test_a_session_that_is_no_thread_or_a_silent_one_is_not_named(self):
        anon = ["From another Claude session: make the door wider"]
        self.assertEqual(self.send("make the door wider", CLAUDECODE=1)[1]["sent"], anon)
        with open(os.path.join(self.e.threads, "quiet.md"), "w") as f:
            f.write("---\nname: quiet\nfolder: /tmp\nmodel: opus\nstatus: running\nreport: none\nsession: s2\n---\n")
        self.assertEqual(self.send("make the door wider", CLAUDECODE=1, AGENTIC_THREAD="quiet")[1]["sent"], anon)
        self.e.state("other", "s-other")                                # an adopted session: known by its id
        self.assertEqual(self.send("make the door wider", CLAUDECODE=1, CLAUDE_CODE_SESSION_ID="s-other")[1]["sent"],
                         ["other: make the door wider"])

    def test_only_a_running_session_gets_text(self):
        code, p, err = self.send("hello")
        self.assertEqual(code, 0)
        r = subprocess.run([sys.executable, THREAD, "send", "nosuch", "hello"], capture_output=True, text=True,
                           env=self.e.env)
        self.assertEqual(r.returncode, 2)


ROUND = {"questions": [
    {"question": "Which start?", "header": "Start", "options": [{"label": "A", "description": "a"},
                                                                {"label": "B", "description": "b"}]},
    {"question": "How much?", "header": "Budget", "options": [{"label": "Low", "description": "l"},
                                                              {"label": "High", "description": "h"}]}]}


class AskInWindowTest(WatchBase):
    """Threads ask in their own window; `thread owner-away` says when the owner can't see it, and `thread watch`
    forgets the marker of a thread that no longer runs (owner, 2026-12-08)."""

    def away(self, **env):
        r = subprocess.run([sys.executable, THREAD, "owner-away"], capture_output=True, text=True,
                           env={**self.e.env, "THREAD_QS_LOCK": "^demo-qs-lock$", **env})
        return r.returncode, r.stdout.strip()

    def test_owner_away_from_a_lock_screen_or_night_mode(self):
        env = {"THREAD_LOCK_PROCS": "demo-lock-none"}
        self.assertEqual(self.away(**env), (1, ""))
        lock = os.path.join(self.e.dir, "demo-lock")
        shutil.copy(shutil.which("sleep"), lock)
        p = subprocess.Popen([lock, "30"])
        try:
            self.assertEqual(self.away(THREAD_LOCK_PROCS="demo-lock"), (0, "the screen is locked"))
        finally:
            p.kill()
            p.wait()
        night = os.path.join(self.e.dir, "state", "night")
        os.makedirs(night, exist_ok=True)
        with open(os.path.join(night, "state.json"), "w") as f:
            json.dump({"until_text": "07:00"}, f)
        self.assertEqual(self.away(**env), (0, "night mode is on"))
        with open(os.path.join(night, "state.json"), "w") as f:               # the machine went down in that night
            json.dump({"until_text": "07:00", "boot_id": "an-earlier-boot"}, f)
        self.assertEqual(self.away(**env), (1, ""))

    def test_the_brief_says_ask_here_and_watch_drops_a_marker_without_a_thread(self):
        self.threads([("demo", "1/3 working", "busy")])
        asking = os.path.join(self.e.dir, "state", "agentic", "asking")
        os.makedirs(asking)
        for n in ("demo", "gone"):
            open(os.path.join(asking, n), "w").close()
        with open(self.wins + ".asking", "w") as f:                    # gold tabs: demo asks, old's mark is gone
            f.write("demo\t%1\t1\nold\t%2\t1\nplain\t%3\t\n")
        self.e.run("watch")
        self.assertEqual(sorted(os.listdir(asking)), ["demo"])          # young, and the owner is here
        with open(self.wins + ".set") as f:
            self.assertEqual(f.read().splitlines(), ["set-option -wu -t %2 @asking"])
        r = subprocess.run([sys.executable, THREAD, "handover"], capture_output=True, text=True, env=self.e.env)
        self.assertNotEqual(r.returncode, 0)


class AskWhereTest(WatchBase):
    """Where a thread's question shows (2026-12-17): a dialog in its window while the owner works with it there,
    else a round through the main chat; `thread list` and `thread progress` say which, in plain words."""

    def setUp(self):
        super().setUp()
        self.e.env["THREAD_AWAY"] = ""
        self.now = time.time() - T0
        self.threads([("demo", "1/3 asking", "waiting")])                   # window %0

    def talk(self, ago, session="s-demo"):
        typed = dict(prompt(self.now - ago, "and now?"), origin={"kind": "human"}, promptSource="typed")
        return [typed, answer(self.now - ago + 10)]

    def main_chat(self, ago):
        d = os.path.join(self.e.dir, ".claude", "projects",
                         "-" + os.path.join(self.e.dir, "data", "agentic", "main")[1:].replace("/", "-").replace(".", "-"))
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "m.jsonl"), "w") as f:
            f.writelines(json.dumps(e) + "\n" for e in self.talk(ago))

    def where(self, **env):
        r = subprocess.run([sys.executable, THREAD, "ask-here", "demo"], capture_output=True, text=True,
                           env={**self.e.env, **env})
        return r.returncode, r.stdout.strip()

    def test_a_dialog_only_while_the_owner_works_with_the_thread(self):
        self.assertEqual(self.where(), (1, "the owner is not working with you in your window"))
        self.e.transcript("s-demo", self.talk(120))                         # they typed to it 2 min ago
        self.assertEqual(self.where(), (0, ""))
        self.assertEqual(self.where(THREAD_AWAY="the screen is locked"), (1, "the screen is locked"))
        self.main_chat(60)                                                  # then to the main chat
        self.assertEqual(self.where()[0], 1)
        self.main_chat(600)                                                 # the main chat before the thread
        self.assertEqual(self.where()[0], 0)
        self.e.transcript("s-demo", self.talk(16 * 60))                     # too long ago
        self.assertEqual(self.where()[0], 1)

    def code_typed(self, *ago):
        d = os.path.join(self.e.dir, "state", "agentic", "typed")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "demo.json"), "w") as f:
            json.dump([T0 + self.now - a for a in ago], f)

    def test_the_owner_typed_right_after_a_thread_send(self):
        """2026-12-26: `thread send` at 02:07:14, the owner's prompt at 02:07:26, the question at 02:09:50. The prompt
        counted as code's, and the question went to the main chat."""
        typed = lambda ago, text: dict(prompt(self.now - ago, text), origin={"kind": "human"}, promptSource="typed")
        self.main_chat(171)                                                 # the main chat, whose turn ran the send
        self.code_typed(156)
        for sent in ("From the main chat: go on with step 2", "go on with step 2"):
            before = [typed(473, "is it live?"), answer(self.now - 460), typed(156.03, sent)]
            self.e.transcript("s-demo", before + [answer(self.now - 100)])
            self.assertEqual(self.where()[0], 1, "only code typed since")
            self.e.transcript("s-demo", before + [typed(144, "move the button to a corner"), answer(self.now - 100)])
            self.assertEqual(self.where(), (0, ""))
            self.e.transcript("s-demo", before[:2] + [typed(160, "move the button"), before[2], answer(self.now - 100)])
            self.assertEqual(self.where(), (0, ""), "typed 4 s before it")
        # Sent while a turn ran, it is recorded as a waiting one, and the owner's next prompt is still theirs.
        waited = {"type": "attachment", "timestamp": iso(self.now - 156), "attachment": {
            "type": "queued_command", "prompt": "go on with step 2", "origin": {"kind": "human"}}}
        self.e.transcript("s-demo", [waited, answer(self.now - 150), typed(144, "move the button")])
        self.assertEqual(self.where(), (0, ""))

    def test_typed_while_a_turn_ran_counts_in_both_windows(self):
        waited = lambda ago: {"type": "attachment", "timestamp": iso(self.now - ago), "attachment": {
            "type": "queued_command", "prompt": "a smaller one, please", "origin": {"kind": "human"}}}
        self.main_chat(200)
        self.e.transcript("s-demo", self.talk(300) + [waited(100)])
        self.assertEqual(self.where(), (0, ""))
        main = glob.glob(os.path.join(self.e.dir, ".claude", "projects", "*", "m.jsonl"))[0]
        with open(main, "a") as f:
            f.write(json.dumps(waited(60)) + "\n")
        self.assertEqual(self.where()[0], 1)

    def test_a_long_turn_does_not_hide_the_owners_prompt(self):
        """2026-12-26: only the transcript's last 400 lines counted, and 390 of 941 prompts of the owner had more after
        them within 15 min: a thread they were talking to took them for gone."""
        busy = [x for i in range(300) for x in (bash(self.now - 100, f"b{i}", "true"), result(self.now - 99, f"b{i}", "ok"))]
        path = self.e.transcript("s-demo", self.talk(120) + busy)
        self.assertEqual(self.where(), (0, ""))
        self.assertEqual(subprocess.run([sys.executable, THREAD, "talking", "demo"], env=self.e.env).returncode, 0)
        out = self.e.run("signal", "demo", "--transcript", path)
        self.assertEqual(out.split("\t")[2].strip(), "owner")                # the main chat hears nothing of this stop
        self.main_chat(60)
        main = glob.glob(os.path.join(self.e.dir, ".claude", "projects", "*", "m.jsonl"))[0]
        with open(main, "a") as f:
            f.writelines(json.dumps(x) + "\n" for x in busy)
        self.assertEqual(self.where()[0], 1, "they wrote to the main chat since")

    def test_after_a_long_turn_an_old_needs_is_over_and_a_handoff_is_one(self):
        busy = [x for i in range(300) for x in (bash(self.now - 100, f"b{i}", "true"), result(self.now - 99, f"b{i}", "ok"))]
        self.e.env["AGENTIC_THREAD"] = ""
        self.e.run("needs", "demo", "say OK")
        at = os.path.join(self.e.threads, ".run", "demo.needs-at")
        with open(at, "w") as f:
            f.write(str(T0 + self.now - 5000))                              # set long before this turn
        self.e.run("step", "demo", "2/3", "last")
        path = self.e.transcript("s-demo", [prompt(self.now - 4000, "OK, go on")] + busy)
        with open(os.path.join(self.e.threads, "demo.md")) as f:
            text = f.read()
        with open(os.path.join(self.e.threads, "demo.md"), "w") as f:
            f.write(text.replace("progress: 2/3 last", "progress: 3/3 done"))
        self.assertEqual(self.e.run("signal", "demo", "--transcript", path).split("\t")[0], "done")
        # Another thread's message began the turn, the answer went back to it early, then 600 lines of work.
        peer = {"type": "user", "isMeta": True, "timestamp": iso(self.now - 4000), "origin": {
            "kind": "peer", "from": "uds:/x", "name": "other"}, "message": {"content": "look at this"}}
        back = {"type": "assistant", "timestamp": iso(self.now - 3990), "message": {"content": [
            {"type": "tool_use", "id": "m1", "name": "SendMessage", "input": {"to": "other", "message": "done"}}]}}
        path = self.e.transcript("s-demo", [peer, back] + busy)
        self.e.run("step", "demo", "1/3", "next")
        self.assertEqual(self.e.run("signal", "demo", "--transcript", path).split("\t")[2].strip(), "peer")

    def test_after_a_handover_by_hand_the_re_ask_goes_to_the_main_chat(self):
        self.e.transcript("s-demo", self.talk(60))
        handed = os.path.join(self.e.dir, "state", "agentic", "handed")
        os.makedirs(handed)
        open(os.path.join(handed, "demo"), "w").close()                     # `thread handover demo`, owner not away
        self.assertEqual(self.where(), (1, "the owner answers through the main chat now"))
        r = subprocess.run([sys.executable, THREAD, "ask", "--main", "demo"], input=json.dumps(ROUND),
                           capture_output=True, text=True, env=self.e.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(handed, "demo")))        # one round, then as before
        self.assertEqual(self.where(), (0, ""))

    def test_its_window_in_front_is_working_with_it(self):
        foot = os.path.join(self.e.dir, "foot")
        shutil.copy(shutil.which("sleep"), foot)
        proc = subprocess.Popen([foot, "60"])
        self.addCleanup(proc.kill)
        with open(os.path.join(self.bin, "hyprctl"), "w") as f:
            f.write(f'#!/bin/sh\necho \'{{"pid": {proc.pid}}}\'\n')
        os.chmod(os.path.join(self.bin, "hyprctl"), 0o755)
        with open(self.wins + ".clients", "w") as f:
            f.write(f"{proc.pid}:%0\n")
        self.assertEqual(self.where(), (0, ""))
        os.remove(self.wins + ".clients")
        self.assertEqual(self.where()[0], 1)

    def test_thread_ask_is_refused_while_the_owner_works_with_it_unless_main(self):
        self.e.transcript("s-demo", self.talk(60))
        r = subprocess.run([sys.executable, THREAD, "ask", "demo"], input=json.dumps(ROUND), capture_output=True,
                           text=True, env=self.e.env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ask with AskUserQuestion there", r.stderr)
        r = subprocess.run([sys.executable, THREAD, "ask", "--main", "demo"], input=json.dumps(ROUND),
                           capture_output=True, text=True, env=self.e.env)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_list_and_progress_say_where_the_questions_wait(self):
        asking = os.path.join(self.e.dir, "state", "agentic", "asking")
        os.makedirs(asking)
        with open(os.path.join(asking, "demo"), "w") as f:
            json.dump({"at": 0, "headers": "Start, Budget", "pane": "%0"}, f)
        text = "asks you in its window: Start, Budget (an open dialog there; `dock show demo`)"
        self.assertIn(text, self.e.run("progress", "--brief"))
        self.assertIn(text, self.e.run("list"))
        os.remove(os.path.join(asking, "demo"))
        subprocess.run([sys.executable, THREAD, "ask", "--main", "demo"], input=json.dumps(ROUND),
                       capture_output=True, text=True, env=self.e.env)
        rnd = json.load(open(os.path.join(self.e.threads, "demo.questions.json")))
        text = (f"[questions] 2 questions (Start, Budget), round {rnd['round']}, waiting for the main chat here: "
                "`thread questions demo --json`")
        brief = self.e.run("progress", "--brief")
        self.assertIn("demo needs you", brief)
        self.assertIn(text, brief)
        self.assertNotIn("last:", brief)
        self.assertIn(text, self.e.run("list"))
        self.assertEqual(json.loads(self.e.run("list", "--json"))[0]["asking"], text)
        rnd["forwarded"] = "otherhost"
        with open(os.path.join(self.e.threads, "demo.questions.json"), "w") as f:
            json.dump(rnd, f)
        self.assertIn(f"round {rnd['round']}, sent to the main chat on otherhost", self.e.run("progress", "--brief"))


class AskTest(unittest.TestCase):
    """`thread ask` tells the main chat itself, so a thread that keeps working after asking is heard."""

    def setUp(self):
        self.e = Env()
        self.e.state("demo", "s-demo", progress="1/3 asking")
        self.bin = os.path.join(self.e.dir, ".local", "bin")
        self.calls = os.path.join(self.e.dir, "inbox.calls")
        os.makedirs(self.bin)

    def tearDown(self):
        self.e.close()

    def inbox(self, code=0):
        with open(os.path.join(self.bin, "inbox"), "w") as f:
            f.write(f'#!/bin/sh\nprintf "%s\\t" "$@" >> "{self.calls}"; echo >> "{self.calls}"; exit {code}\n')
        os.chmod(os.path.join(self.bin, "inbox"), 0o755)

    def ask(self, *opts):
        r = subprocess.run([sys.executable, THREAD, "ask", *opts, "demo"], input=json.dumps(ROUND), capture_output=True,
                           text=True, env=self.e.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout, json.load(open(os.path.join(self.e.threads, "demo.questions.json")))

    def sent(self):
        try:
            return [l.rstrip("\t").split("\t") for l in open(self.calls).read().splitlines()]
        except OSError:
            return []

    def test_help_prints_usage_and_an_unknown_option_is_refused(self):
        r = subprocess.run([sys.executable, THREAD, "ask", "--help"], capture_output=True, text=True, env=self.e.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("thread ask [--main] [<name>]", r.stdout)
        r = subprocess.run([sys.executable, THREAD, "ask", "demo", "--json"], capture_output=True, text=True,
                           env=self.e.env, input="{}")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unknown option --json", r.stderr)

    def test_asking_sends_one_questions_line_and_the_stop_sends_none(self):
        self.inbox()
        out, rnd = self.ask()
        self.assertIn("the main chat is told", out)
        self.assertEqual(self.sent(), [["add", "--wake", "questions", "thread",
                                        f"'demo': 2 questions (Start, Budget), round {rnd['round']}"]])
        self.assertIn("notified", rnd)
        tp = self.e.transcript("s-demo", [prompt(0), answer(5)])
        self.assertEqual(self.e.run("signal", "demo", "--transcript", tp), "questions\t2 questions\tnotified\tquiet\n")

    def test_a_second_ask_waits_for_the_answers_or_a_withdraw(self):
        self.inbox()
        _, first = self.ask()
        r = subprocess.run([sys.executable, THREAD, "ask", "demo"], input=json.dumps(ROUND), capture_output=True,
                           text=True, env=self.e.env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("already has an open round", r.stderr)
        later = datetime.now(timezone.utc) + timedelta(seconds=60)
        self.e.transcript("s-demo", [prompt(0), {"type": "user", "timestamp": later.isoformat().replace("+00:00", "Z"),
                                                 "origin": {"kind": "human"},
                                                 "message": {"role": "user", "content": "the owner said: A"}}])
        r = subprocess.run([sys.executable, THREAD, "ask", "demo", "--main"], input=json.dumps(ROUND),
                           capture_output=True, text=True, env=self.e.env)
        self.assertNotEqual(r.returncode, 0)                            # answered in words: the thread says so
        self.assertIn("thread withdraw", r.stderr)
        self.e.run("withdraw", "demo")
        late = subprocess.run([sys.executable, THREAD, "answer", "demo"], capture_output=True, text=True, env=self.e.env,
                              input=json.dumps({"round": first["round"], "answers": {"x": "y"}}))
        self.assertEqual(late.returncode, 4)
        self.assertIn("was withdrawn", late.stderr)
        time.sleep(1.1)                                                 # round ids are per second
        _, second = self.ask("--main")
        self.assertNotEqual(second["round"], first["round"])

    def test_without_an_inbox_or_when_it_fails_the_stop_still_sends_it(self):
        out, rnd = self.ask()                                           # no inbox at all
        self.assertNotIn("told", out)
        self.assertNotIn("notified", rnd)
        self.assertEqual(self.e.run("signal", "demo"), "questions\t2 questions\t\n")
        os.remove(os.path.join(self.e.threads, "demo.questions.json"))
        self.inbox(code=1)                                              # an inbox that fails
        out, rnd = self.ask()
        self.assertEqual(len(self.sent()), 1)
        self.assertNotIn("notified", rnd)
        self.assertEqual(self.e.run("signal", "demo"), "questions\t2 questions\t\n")


class TwoMachineBase(unittest.TestCase):
    """The owner at the other machine (2026-12-10): a round asked while they are away from this one goes to the main
    chat of the machine they are at, is read and answered from there through `peer thread`, and comes back here when
    nobody is there to answer. Two throwaway homes, `pc` (asks) and `lap`; the stub ssh runs a command in the
    other home, or fails like a machine that is off. A file `away` in a home is what `thread owner-away` says there
    (empty: the owner is there); without it the flag and an always-open lock decide."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="thread-2m-")
        stubs = os.path.join(self.dir, "stubs")
        os.makedirs(stubs)
        self.home = {h: os.path.join(self.dir, h) for h in ("pc", "lap")}
        for h, other in (("pc", "lap"), ("lap", "pc")):
            d = self.home[h]
            local = os.path.join(d, ".local", "bin")
            os.makedirs(local)
            os.makedirs(os.path.join(d, "data", "agentic", "threads"))
            for name in ("thread", "peer", "inbox"):
                shutil.copy(os.path.join(os.path.dirname(THREAD), name), local)
            with open(os.path.join(local, "claude"), "w") as f:      # live sessions: $HOME/agents.json
                f.write('#!/bin/sh\nif [ -f "$HOME/agents.json" ]; then cat "$HOME/agents.json"; else echo "[]"; fi\n')
            os.chmod(os.path.join(local, "claude"), 0o755)
            os.makedirs(os.path.join(d, "conf", "peer"))
            with open(os.path.join(d, "conf", "peer", "collect"), "w") as f:
                f.write(f"# the other machine\n{other} {h}\n")
        with open(os.path.join(stubs, "tmux"), "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        # A home's environment; `away` there sets THREAD_AWAY, else no lock is ever seen.
        with open(os.path.join(stubs, "homeenv"), "w") as f:
            f.write('R=$1; shift\nexport HOME=$R XDG_DATA_HOME=$R/data XDG_STATE_HOME=$R/state XDG_CACHE_HOME=$R/cache '
                    'XDG_CONFIG_HOME=$R/conf THREAD_LOCK_PROCS=no-such-lock THREAD_QS_LOCK=\'^no-such-qs$\'\n'
                    'if [ -f "$R/away" ]; then export THREAD_AWAY="$(cat "$R/away")"; else unset THREAD_AWAY; fi\n'
                    'exec "$@"\n')
        with open(os.path.join(stubs, "ssh"), "w") as f:
            f.write('#!/bin/bash\nwhile [ "$1" = -o ]; do shift 2; done\nR=$TEST_DIR/$1; shift\n'
                    '[ -d "$R" ] && [ ! -e "$R/off" ] || { echo "ssh: connect: No route to host" >&2; exit 255; }\n'
                    'exec bash "$TEST_DIR/stubs/homeenv" "$R" bash -c "$*"\n')
        for n in ("tmux", "ssh"):
            os.chmod(os.path.join(stubs, n), 0o755)
        self.base = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTIC_", "CLAUDE", "TMUX", "XDG_"))}
        self.base.update(PATH=stubs + os.pathsep + os.environ["PATH"], TEST_DIR=self.dir, TMUX_TMPDIR=self.dir)
        fm = ["name: demo", "folder: /tmp", "model: opus", "status: running", "session: s-demo",
              "started: 2026-01-05 11:00", "updated: 2026-01-05 11:00", "progress: 1/3 asking"]
        with open(os.path.join(self.home["pc"], "data", "agentic", "threads", "demo.md"), "w") as f:
            f.write("---\n" + "\n".join(fm) + "\n---\n\n## Goal\ndemo\n")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def away(self, h, why):
        """What `thread owner-away` says on h: None = decided by the flag (no lock is ever up)."""
        f = os.path.join(self.home[h], "away")
        if why is None:
            if os.path.exists(f):
                os.remove(f)
        else:
            with open(f, "w") as fh:
                fh.write(why)

    def run_on(self, h, *args, stdin="", code=0):
        r = subprocess.run(["bash", os.path.join(self.dir, "stubs", "homeenv"), self.home[h],
                            os.path.join(self.home[h], ".local", "bin", "thread"), *args],
                           input=stdin, capture_output=True, text=True, env=self.base, timeout=60)
        self.assertEqual(r.returncode, code, f"thread {' '.join(args)} on {h}: {r.stdout}{r.stderr}")
        return r.stdout

    def questions_lines(self, h):
        try:
            with open(os.path.join(self.home[h], "state", "agentic", "inbox.jsonl")) as f:
                return [e["text"] for e in map(json.loads, f) if e["level"] == "questions"]
        except OSError:
            return []

    def round(self):
        return json.load(open(os.path.join(self.home["pc"], "data", "agentic", "threads", "demo.questions.json")))



class TwoMachineAskTest(TwoMachineBase):
    """See TwoMachineBase: question rounds between the two machines."""

    def test_a_round_goes_to_the_machine_the_owner_is_at_and_is_answered_from_there(self):
        self.away("pc", "the screen is locked")
        self.away("lap", "")
        out = self.run_on("pc", "ask", "demo", stdin=json.dumps(ROUND))
        self.assertIn("main chat on lap is told", out)
        rnd = self.round()
        self.assertEqual(rnd["forwarded"], "lap")
        self.assertEqual(self.questions_lines("pc"), [])
        self.assertEqual(self.questions_lines("lap"), [f"'pc:demo': 2 questions (Start, Budget), round {rnd['round']}"])
        self.assertEqual(self.run_on("pc", "signal", "demo"), "questions\t2 questions\tnotified\tquiet\n")   # no second line
        got = json.loads(self.run_on("lap", "questions", "pc:demo", "--json"))
        self.assertEqual((got["thread"], got["round"], got["questions"]), ("pc:demo", rnd["round"], rnd["questions"]))
        ans = {"round": rnd["round"], "answers": {"Which start?": "A", "How much?": "free text; $(touch x) `y`"}}
        self.run_on("lap", "answer", "pc:demo", stdin=json.dumps(ans), code=3)     # stored there; demo isn't running
        self.assertEqual(self.round()["answers"], ans["answers"])
        self.run_on("lap", "answer", "pc:demo", stdin=json.dumps(ans), code=4)     # a second answer is refused
        self.assertFalse(os.path.exists(os.path.join(self.home["pc"], "x")))
        self.assertIn("no open questions", self.run_on("lap", "questions", "pc:demo"))

    def test_without_proof_the_owner_is_there_the_round_stays_here(self):
        self.away("pc", "the screen is locked")
        self.away("lap", "the screen is locked")
        self.run_on("pc", "ask", "demo", stdin=json.dumps(ROUND))
        self.assertNotIn("forwarded", self.round())
        self.assertEqual(len(self.questions_lines("pc")), 1)
        self.assertEqual(self.questions_lines("lap"), [])
        os.remove(os.path.join(self.home["pc"], "data", "agentic", "threads", "demo.questions.json"))
        self.away("lap", "")
        open(os.path.join(self.home["lap"], "off"), "w").close()                 # present, but off now
        self.run_on("pc", "ask", "demo", stdin=json.dumps(ROUND))
        self.assertNotIn("forwarded", self.round())
        self.assertEqual(len(self.questions_lines("pc")), 2)
        self.assertEqual(self.questions_lines("lap"), [])
        r = subprocess.run(["bash", os.path.join(self.dir, "stubs", "homeenv"), self.home["pc"],
                            os.path.join(self.home["pc"], ".local", "bin", "thread"), "answer", "lap:demo"],
                           input="{}", capture_output=True, text=True, env=self.base, timeout=60)
        self.assertEqual(r.returncode, 75, r.stderr)
        self.assertIn("lap was not reached", r.stderr)

    def test_the_away_flag_sends_rounds_to_the_named_machine_and_ends_after_a_lock(self):
        self.away("pc", None)
        self.away("lap", "the screen is locked")             # the flag names lap: no check there
        self.run_on("pc", "owner-away", code=1)
        self.assertIn("the owner is at lap", self.run_on("pc", "away", "on"))   # the one other host
        self.assertEqual(self.run_on("pc", "owner-away"), "the owner is at lap (thread away)\n")
        self.assertEqual(json.loads(self.run_on("pc", "owner-away", "--json")), {"away": "the owner is at lap (thread away)"})
        self.run_on("pc", "ask", "demo", stdin=json.dumps(ROUND))
        self.assertEqual(self.round()["forwarded"], "lap")
        self.assertEqual(len(self.questions_lines("lap")), 1)
        self.run_on("pc", "watch")                            # unlocked all along: the flag stays
        self.run_on("pc", "owner-away")
        lock = os.path.join(self.dir, "demo-lock")
        shutil.copy(shutil.which("sleep"), lock)
        p = subprocess.Popen([lock, "30"])
        try:
            r = subprocess.run(["bash", os.path.join(self.dir, "stubs", "homeenv"), self.home["pc"], "env",
                                "THREAD_LOCK_PROCS=demo-lock", os.path.join(self.home["pc"], ".local", "bin", "thread"),
                                "watch"], capture_output=True, text=True, env=self.base, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
        finally:
            p.kill()
            p.wait()
        self.run_on("pc", "owner-away")                       # locked once: still on until the unlock is seen
        self.run_on("pc", "watch")                            # unlocked again: the owner is back
        self.run_on("pc", "owner-away", code=1)
        self.assertIn("was not on", self.run_on("pc", "away", "off"))

    def test_a_forwarded_round_comes_back_as_soon_as_the_owner_is_here_again(self):
        # 2026-12-17: the owner came back to this machine and nothing here showed the round sent to the other one.
        self.away("pc", "the screen is locked")
        self.away("lap", "")
        self.run_on("pc", "ask", "demo", stdin=json.dumps(ROUND))
        rnd = self.round()
        self.assertIn(f"round {rnd['round']}, sent to the main chat on lap", self.run_on("pc", "list"))
        self.away("pc", "")                                   # unlocked here, a minute later
        self.run_on("pc", "watch")
        self.run_on("pc", "watch")                            # told here once
        self.assertEqual(self.questions_lines("pc"), [f"'demo': 2 questions (Start, Budget), round {rnd['round']}"])
        self.assertIn(f"round {rnd['round']}, waiting for the main chat here", self.run_on("pc", "list"))
        ans = {"round": rnd["round"], "answers": {"Which start?": "A", "How much?": "Low"}}
        self.run_on("pc", "answer", "demo", stdin=json.dumps(ans), code=3)
        self.run_on("lap", "answer", "pc:demo", stdin=json.dumps(ans), code=4)   # the other main chat: too late

    def test_a_forwarded_round_nobody_answers_comes_back_once_the_owner_left_there(self):
        self.away("pc", "the screen is locked")
        self.away("lap", "")
        self.run_on("pc", "ask", "demo", stdin=json.dumps(ROUND))
        self.run_on("pc", "watch")                            # young: stays on lap
        self.assertEqual(self.questions_lines("pc"), [])
        rnd = self.round()
        rnd["asked"] = (datetime.now() - timedelta(minutes=25)).isoformat(timespec="seconds")
        with open(os.path.join(self.home["pc"], "data", "agentic", "threads", "demo.questions.json"), "w") as f:
            json.dump(rnd, f)
        self.run_on("pc", "watch")                            # old, but the owner is still at lap
        self.assertEqual(self.questions_lines("pc"), [])
        self.away("lap", "the screen is locked")
        self.run_on("pc", "watch")
        self.run_on("pc", "watch")                            # told here once
        self.assertEqual(self.questions_lines("pc"), [f"'demo': 2 questions (Start, Budget), round {rnd['round']}"])
        self.assertIn("returned", self.round())


class PeerViewTest(TwoMachineBase):
    """The other machine's threads and lead projects on this one (consult 2026-12-15): `thread peers fetch` asks pc
    for its snapshot through `peer thread`, keeps it, and `thread progress` shows it with its age, or since when
    pc does not answer; text from there arrives as one plain line."""

    def setUp(self):
        super().setUp()
        pc = self.home["pc"]
        with open(os.path.join(pc, "agents.json"), "w") as f:
            json.dump([{"sessionId": "s-demo", "state": "busy"}], f)
        os.makedirs(os.path.join(pc, "state", "agentic", "progress"))
        with open(os.path.join(pc, "state", "agentic", "progress", "demo.json"), "w") as f:
            json.dump({"at": time.time(), "state": "working", "since": time.time() - 600,
                       "detail": "Bash: make \x1b[31mtest\nsecond line"}, f)
        with open(os.path.join(pc, "state", "agentic", "leads.json"), "w") as f:
            json.dump({"shop": {"landed": 3, "total": 7, "now": "step 4: checkout", "now_at": time.time(),
                                "at": time.time()},
                       "bad name;rm": {"landed": 1, "total": 2, "at": time.time()}}, f)
        with open(os.path.join(self.home["lap"], "conf", "peer", "collect"), "w") as f:
            f.write("# the other machine\npc lap PC\n")

    def cache(self):
        return json.load(open(os.path.join(self.home["lap"], "cache", "agentic", "peers.json")))

    def test_the_snapshot_crosses_over_and_progress_shows_it_with_its_age(self):
        out = self.run_on("lap", "peers", "fetch")
        self.assertIn("pc: ok", out)
        v = self.cache()["pc"]["view"]
        self.assertEqual([(r["name"], r["state"], r["step"], r["total"]) for r in v["threads"]],
                         [("demo", "working", 1, 3)])
        self.assertEqual(v["threads"][0]["detail"], "Bash: make [31mtest second line")
        self.assertEqual(list(v["leads"]), ["shop"])              # a name that is no slug is dropped
        out = self.run_on("lap", "progress", "--brief")
        self.assertIn("Other machine PC (0 min ago): demo working for 10 min, step 1 of ~3", out)
        self.assertIn("project shop 3/7: step 4: checkout", out)
        self.assertIn("PC (0 min ago): demo working", self.run_on("lap", "progress"))

    def test_a_machine_that_is_off_shows_since_when_and_not_its_old_threads(self):
        self.run_on("lap", "peers", "fetch")
        open(os.path.join(self.home["pc"], "off"), "w").close()
        c = json.load(open(os.path.join(self.home["lap"], "cache", "agentic", "peers.json")))
        c["pc"]["fetched"] -= 3600                                 # the last answer was an hour ago
        json.dump(c, open(os.path.join(self.home["lap"], "cache", "agentic", "peers.json"), "w"))
        self.assertIn("pc: offline", self.run_on("lap", "peers", "fetch"))
        first = self.cache()["pc"]["down_since"]
        time.sleep(1.1)
        self.run_on("lap", "peers", "fetch")
        self.assertEqual(self.cache()["pc"]["down_since"], first)  # not moved by every failed ask
        out = self.run_on("lap", "peers")
        self.assertRegex(out, r"^PC offline since \d\d:\d\d, last answer \d\d:\d\d$")
        self.assertNotIn("demo", self.run_on("lap", "progress", "--brief"))
        os.remove(os.path.join(self.home["pc"], "off"))
        self.run_on("lap", "peers", "fetch")
        self.assertIsNone(self.cache()["pc"]["down_since"])
        self.assertIn("PC (0 min ago)", self.run_on("lap", "peers"))

    def test_an_older_thread_there_says_pull_dotfiles_not_offline(self):
        with open(os.path.join(self.home["pc"], ".local", "bin", "thread"), "w") as f:
            f.write("#!/bin/sh\necho \"thread: unknown command '$1'\" >&2\nexit 2\n")
        self.assertIn("pc: error", self.run_on("lap", "peers", "fetch"))
        out = self.run_on("lap", "peers")
        self.assertIn("PC: answers, but its `thread snapshot` failed", out)
        self.assertIn("pull dotfiles there", out)

    def test_a_machine_offline_for_more_than_a_day_is_no_longer_shown(self):
        open(os.path.join(self.home["pc"], "off"), "w").close()
        self.run_on("lap", "peers", "fetch")
        self.assertIn("PC offline", self.run_on("lap", "progress", "--brief"))
        path = os.path.join(self.home["lap"], "cache", "agentic", "peers.json")
        c = json.load(open(path))
        c["pc"]["down_since"] -= 25 * 3600
        json.dump(c, open(path, "w"))
        self.assertNotIn("PC", self.run_on("lap", "progress", "--brief"))

    def test_no_other_machine_prints_nothing_extra(self):
        os.remove(os.path.join(self.home["lap"], "conf", "peer", "collect"))
        self.run_on("lap", "peers", "fetch")
        self.assertNotIn("Other machine", self.run_on("lap", "progress", "--brief"))


class PeerSendTest(TwoMachineBase):
    """`peer thread <host> send <name> <text>` (consult 2026-12-15): the owner's words go straight into a thread on
    the other machine, headed as from this machine's main chat, and the main chat there gets a copy. The text travels
    on stdin, so nothing in it is ever run."""

    def setUp(self):
        super().setUp()
        with open(os.path.join(self.dir, "stubs", "tmux"), "w") as f:
            f.write(SEND_TMUX)

    def peer(self, *args, stdin="", code=0):
        r = subprocess.run(["bash", os.path.join(self.dir, "stubs", "homeenv"), self.home["lap"],
                            os.path.join(self.home["lap"], ".local", "bin", "peer"), "thread", *args],
                           input=stdin, capture_output=True, text=True, env=self.base, timeout=60)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r

    def sent(self):
        try:
            return json.load(open(os.path.join(self.home["pc"], "pane.json")))["sent"]
        except OSError:
            return []

    def inbox(self):
        try:
            with open(os.path.join(self.home["pc"], "state", "agentic", "inbox.jsonl")) as f:
                return [json.loads(l) for l in f]
        except OSError:
            return []

    def test_the_text_arrives_whole_with_its_origin_and_nothing_in_it_runs(self):
        mark = os.path.join(self.dir, "ran")
        text = f'it\'s "quoted" $(touch {mark}) `touch {mark}`; and ; rm -rf x\nsecond line'
        self.peer("pc", "send", "demo", text)
        head = ("From the main chat on lap (`peer thread send`; a session's message, not typed by the owner "
                "here):")
        self.assertEqual(self.sent(), [head + "\n" + text])
        self.assertFalse(os.path.exists(mark))
        copy = self.inbox()[-1]
        self.assertEqual((copy["level"], copy["source"]), ("info", "lap"))
        self.assertIn("sent to thread demo: it's", copy["text"])
        self.assertTrue(copy["untrusted"])                         # another session's text: data there
        self.peer("pc", "send", "demo", "-", stdin="from stdin\n")
        self.assertEqual(self.sent()[-1], head + "\nfrom stdin")

    def test_not_typed_there_goes_to_that_main_chat_to_pass_on(self):
        r = self.peer("pc", "send", "nobody", "hello", code=2)
        self.assertIn("the main chat here has it", r.stderr)
        e = self.inbox()[-1]
        self.assertIn("for thread nobody, not typed there", e["text"])
        self.assertIn("hello", e["text"])
        self.assertEqual(self.sent(), [])

    def test_an_offline_machine_says_75_and_a_long_text_is_refused_whole(self):
        open(os.path.join(self.home["pc"], "off"), "w").close()
        self.peer("pc", "send", "demo", "hello", code=75)
        os.remove(os.path.join(self.home["pc"], "off"))
        r = self.peer("pc", "send", "demo", "x" * 4001, code=1)
        self.assertIn("nothing sent", r.stderr)
        self.peer("pc", "send", "main", "hello", code=1)            # the main chat there: peer send, not this
        self.peer("pc", "send", "bad;name", "hello", code=1)
        self.assertEqual(self.sent(), [])

    def test_the_head_counts_as_a_relay_not_as_the_owner(self):
        from importlib.machinery import SourceFileLoader
        import importlib.util
        loader = SourceFileLoader("thread_mod", THREAD)
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("thread_mod", loader))
        loader.exec_module(mod)
        self.assertTrue(mod.RELAY_TEXT.search("From the main chat on lap (`peer thread send`; a session's message"))


class NeedsTest(unittest.TestCase):
    """`thread needs` from the thread itself tells the owner at once, once per text (2026-11-26: a thread lost
    its link to a device and nobody heard until it stopped)."""

    def setUp(self):
        self.e = Env()
        self.e.state("demo", "s-demo", progress="2/5 copying")
        self.bin = os.path.join(self.e.dir, ".local", "bin")
        os.makedirs(self.bin)
        self.calls = os.path.join(self.e.dir, "calls")
        for tool in ("inbox", "desk"):
            with open(os.path.join(self.bin, tool), "w") as f:
                f.write(f'#!/bin/sh\nprintf "{tool}\\t" >> "{self.calls}"; printf "%s\\t" "$@" >> "{self.calls}"; '
                        f'echo >> "{self.calls}"\n')
            os.chmod(os.path.join(self.bin, tool), 0o755)

    def tearDown(self):
        self.e.close()

    def needs(self, *args, inside="demo"):
        env = dict(self.e.env, AGENTIC_THREAD=inside)
        r = subprocess.run([sys.executable, THREAD, "needs", *args], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def sent(self):
        try:
            return [l.rstrip("\t").split("\t") for l in open(self.calls).read().splitlines()]
        except OSError:
            return []

    def test_a_long_needs_line_is_kept_whole_and_only_the_inbox_line_is_shortened(self):
        text = "Open the build page, sign in, press Publish, wait for the green tick. " * 4 + "Then send me its address."
        out = self.needs(text)
        self.assertIn("Then send me its address.", out)
        with open(os.path.join(self.e.threads, "demo.md")) as f:
            self.assertIn("needs: " + text, f.read())                         # the state file has all of it
        line = self.sent()[0][-1]
        self.assertLessEqual(len(line), 240)
        self.assertTrue(line.endswith("(…, thread show demo)"), line)
        tp = self.e.transcript("s-demo", [prompt(0), answer(5)])
        label, detail, sent, bell = self.e.run("signal", "demo", "--transcript", tp).rstrip("\n").split("\t")
        self.assertEqual((label, bell), ("needs", "quiet"))
        self.assertTrue(detail.endswith("(…, thread show demo)") and len(detail) <= 200, detail)
        r = subprocess.run([sys.executable, THREAD, "needs", "x" * 1001], capture_output=True, text=True,
                           env=dict(self.e.env, AGENTIC_THREAD="demo"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Open for the owner", r.stderr)

    def test_help_or_an_unknown_option_prints_the_usage_and_sets_nothing(self):
        self.assertIn("thread needs [<name>]", self.needs("--help"))
        self.assertIn("thread needs [<name>]", self.needs("demo", "-h"))
        r = subprocess.run([sys.executable, THREAD, "needs", "--soon", "later"], capture_output=True, text=True,
                           env=dict(self.e.env, AGENTIC_THREAD="demo"))
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("needs:", open(os.path.join(self.e.threads, "demo.md")).read())
        self.assertEqual(self.sent(), [])

    def test_a_new_needs_line_wakes_the_main_chat_once_and_the_stop_only_queues(self):
        out = self.needs("SSH to the laptop dropped at 20:18")
        self.assertIn("told now", out)
        line = ["inbox", "add", "--wake", "needs", "thread", "'demo': needs: SSH to the laptop dropped at 20:18"]
        self.assertEqual(self.sent(), [line])
        self.assertNotIn("told", self.needs("SSH to the laptop dropped at 20:18"))   # same text: nobody again
        self.assertEqual(len(self.sent()), 1)
        tp = self.e.transcript("s-demo", [prompt(0), answer(5)])
        self.assertEqual(self.e.run("signal", "demo", "--transcript", tp),
                         "needs\tSSH to the laptop dropped at 20:18\tnotified\tquiet\n")      # only queued
        self.needs("laptop is off, power it on")                                        # a new text: told
        self.assertEqual(self.sent()[-1][-1], "'demo': needs: laptop is off, power it on")
        self.needs("--clear")
        self.needs("laptop is off, power it on")                                        # broke again after clear
        self.assertEqual(len(self.sent()), 3)
        self.assertEqual(self.e.run("signal", "demo"), "needs\tlaptop is off, power it on\tnotified\tquiet\n")

    def turn(self, ago):
        """A transcript whose last prompt came `ago` seconds from now (negative: in the future)."""
        return self.e.transcript("s-demo", [prompt(time.time() - T0 - ago), answer(time.time() - T0 - ago + 1)])

    def fm(self):
        return open(os.path.join(self.e.threads, "demo.md")).read().split("\n---\n")[0]

    def test_a_final_done_clears_a_needs_from_an_earlier_turn(self):
        self.needs("give the OK for the merge")
        tp = self.turn(-5)                                  # the owner's OK started a later turn
        self.e.run("step", "demo", "5/5", "merged")
        self.assertEqual(self.e.run("signal", "demo", "--transcript", tp), "done\t5/5\t\n")
        self.assertNotIn("needs:", self.fm())
        self.assertNotIn("give the OK", open(os.path.join(self.e.threads, "demo.md")).read())
        self.assertFalse(os.path.exists(os.path.join(self.e.threads, ".run", "demo.needs-told")))

    def test_the_last_step_clears_an_old_needs_itself(self):
        self.needs("give the OK for the merge")
        self.turn(-5)                                       # its transcript, found by session
        self.e.run("step", "demo", "4/5", "merging")
        self.assertIn("needs: give the OK", self.fm())     # not the last step: kept
        self.e.run("step", "demo", "5/5", "merged")
        self.assertNotIn("needs:", self.fm())

    def test_a_needs_set_in_the_finishing_turn_is_kept_and_reported(self):
        tp = self.turn(5)                                   # the turn began 5 s ago
        self.needs("play the new build")
        self.e.run("step", "demo", "6/6", "done")
        self.assertIn("needs: play the new build", self.fm())
        self.assertEqual(self.e.run("signal", "demo", "--transcript", tp), "needs\tplay the new build\tnotified\tquiet\n")
        self.assertIn("needs: play the new build", self.fm())

    def test_clear_empties_it_at_any_step(self):
        self.needs("plug in the stick")
        self.needs("--clear")
        self.assertNotIn("needs:", self.fm())
        self.assertEqual(self.e.run("signal", "demo"), "paused\t2/5\t\n")

    def test_set_by_the_main_chat_or_unsent_tells_nobody_and_the_stop_wakes_as_before(self):
        self.needs("demo", "plug in the stick", inside="")                             # the main chat by hand
        self.assertEqual(self.sent(), [])
        self.assertEqual(self.e.run("signal", "demo"), "needs\tplug in the stick\t\n")
        os.remove(os.path.join(self.bin, "inbox"))                                      # no inbox: not marked told
        self.needs("plug in the stick")
        self.assertEqual(self.e.run("signal", "demo"), "needs\tplug in the stick\t\n")

    def test_a_silent_thread_gets_a_desktop_notification_without_content(self):
        fm_path = os.path.join(self.e.threads, "demo.md")
        text = open(fm_path).read().replace("\n---\n", "\nreport: none\n---\n", 1)
        open(fm_path, "w").write(text)
        self.needs("the capture stopped")
        self.assertEqual(self.sent(), [["desk", "notify", "demo: needs you"]])
        self.assertEqual(self.e.run("signal", "demo").split("\t")[2:], ["silent", "quiet\n"])


class ProfileTest(unittest.TestCase):
    """Profiles: one file per standing thread, `thread profiles` finds mistakes, silent threads stay away from
    the main chat."""

    def setUp(self):
        self.e = Env()
        self.prof = os.path.join(self.e.dir, "profiles")
        os.makedirs(self.prof)
        self.e.env["AGENTIC_PROFILES"] = self.prof
        self.bin = os.path.join(self.e.dir, ".local", "bin")
        os.makedirs(self.bin)
        self.calls = os.path.join(self.e.dir, "inbox.calls")
        with open(os.path.join(self.bin, "inbox"), "w") as f:
            f.write(f'#!/bin/sh\necho "$@" >> "{self.calls}"\n')
        os.chmod(os.path.join(self.bin, "inbox"), 0o755)
        for tool, out in (("claude", "echo '[]'"), ("tmux", "exit 0")):      # no live sessions, no windows
            with open(os.path.join(self.bin, tool), "w") as f:
                f.write("#!/bin/sh\n" + out + "\n")
            os.chmod(os.path.join(self.bin, tool), 0o755)
        self.e.env["PATH"] = self.bin + os.pathsep + self.e.env["PATH"]

    def tearDown(self):
        self.e.close()

    def profile(self, name, head, body="You are a demo."):
        with open(os.path.join(self.prof, name + ".md"), "w") as f:
            f.write("---\n" + head + "\n---\n" + body + "\n")

    def silent_state(self, name="quiet", progress="2/5 scanning 10.0.0.5"):
        self.e.state(name, "s-" + name, progress=progress)
        p = os.path.join(self.e.threads, name + ".md")
        text = open(p).read().replace("status: running\n", "status: running\nprofile: quiet\nreport: none\narchive: never\n")
        open(p, "w").write(text)

    def run_rc(self, *args, stdin=""):
        return subprocess.run([sys.executable, THREAD, *args], input=stdin, capture_output=True, text=True,
                              env=self.e.env)

    def test_profiles_lists_good_files_and_points_out_mistakes(self):
        self.profile("good", "model: haiku   # a comment\nfolder: /tmp\nreport: none\ndescription: A demo.",
                     "<!-- left out -->\nYou are a demo.")
        self.profile("bad", "model: gpt-5\nfolder: /no/such/place\nreport: loud\neffort: huge\ncolour: red", "")
        self.profile("_template", "model: whatever")
        open(os.path.join(self.prof, "README.md"), "w").write("# notes\n")
        r = self.run_rc("profiles")
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stdout, r"good +haiku +/tmp +report none +archive never +effort high +advisor off +not started")
        self.assertIn("A demo.", r.stdout)
        self.profile("builder", "model: opus\nfolder: /tmp")
        self.assertRegex(self.run_rc("profiles").stdout, r"builder +opus .*effort medium")
        for want in ("model 'gpt-5' is not one of", "folder /no/such/place does not exist", "report 'loud'",
                     "unknown field 'colour'", "effort 'huge' is not one of", "no standing prompt"):
            self.assertIn(want, r.stdout)
        self.assertNotIn("_template", r.stdout)
        self.assertNotIn("README", r.stdout)

    def test_a_profile_with_problems_does_not_start(self):
        self.profile("bad", "model: gpt-5\nfolder: /tmp")
        r = self.run_rc("start", "bad")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("model 'gpt-5'", r.stderr)
        r = self.run_rc("start", "bad", "/tmp", "opus")
        self.assertIn("is a profile", r.stderr)

    def test_a_silent_thread_shows_only_its_state(self):
        self.silent_state()
        row = [t for t in json.loads(self.e.run("list", "--json")) if t["name"] == "quiet"][0]
        self.assertNotIn("progress", row)
        self.assertIsNone(row["step"])
        self.assertEqual(row["next"], "")

    def test_a_silent_thread_never_reaches_the_main_chat(self):
        self.silent_state(progress="5/5 done")
        tp = self.e.transcript("s-quiet", [prompt(0), answer(5, "Found the flag in /tmp/loot.txt")])
        self.assertEqual(self.e.run("signal", "quiet", "--transcript", tp), "done\t5/5\tsilent\n")
        self.assertFalse(os.path.exists(os.path.join(self.e.dir, "Notes", "Results")))   # no result card
        r = self.run_rc("ask", "quiet", stdin=json.dumps(ROUND))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("AskUserQuestion", r.stderr)
        self.assertFalse(os.path.exists(self.calls))                                       # no inbox line
        env = dict(self.e.env, AGENTIC_THREAD="quiet")
        r = subprocess.run([sys.executable, THREAD, "send", "main", "hello"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 5)

    def test_a_brief_thread_says_its_state_and_nothing_else(self):
        self.silent_state(progress="5/5 secret plan")
        p = os.path.join(self.e.threads, "quiet.md")
        text = open(p).read().replace("report: none", "report: brief")
        open(p, "w").write(text)
        row = [t for t in json.loads(self.e.run("list", "--json")) if t["name"] == "quiet"][0]
        self.assertNotIn("progress", row)
        self.assertEqual((row["step"], row["next"]), (None, ""))
        tp = self.e.transcript("s-quiet", [prompt(30), answer(5, "Found the secret in /tmp/loot.txt")])
        self.assertEqual(self.e.run("signal", "quiet", "--transcript", tp), "done\t5/5\tsilent\n")
        self.assertFalse(os.path.exists(self.calls))                 # done before this turn: no news
        self.e.run("step", "quiet", "5/5", "secret plan")
        self.e.run("signal", "quiet")                                # a look by hand is not a stop
        self.assertFalse(os.path.exists(self.calls))
        self.e.run("signal", "quiet", "--transcript", tp)
        self.assertEqual(open(self.calls).read(), "add info thread 'quiet': done (private thread)\n")
        self.assertFalse(os.path.exists(os.path.join(self.e.dir, "Notes", "Results")))
        with open(os.path.join(self.bin, "desk"), "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(os.path.join(self.bin, "desk"), 0o755)
        subprocess.run([sys.executable, THREAD, "needs", "say yes to the secret plan"], capture_output=True, check=True,
                       env=dict(self.e.env, AGENTIC_THREAD="quiet", AGENTIC_SILENT="1"))
        self.assertEqual(open(self.calls).read().splitlines()[1:], ["add info thread 'quiet': needs the owner, who was told (private thread)"])
        self.assertIn("s-quiet", self.e.run("silent-sessions"))      # its prompts stay out of journal and atlas
        self.assertNotEqual(self.run_rc("ask", "quiet", stdin=json.dumps(ROUND)).returncode, 0)
        send = lambda: subprocess.run([sys.executable, THREAD, "send", "main", "hello"], capture_output=True, text=True,
                                      env=dict(self.e.env, AGENTIC_THREAD="quiet", AGENTIC_SILENT="1")).returncode
        self.assertEqual(send(), 2)                                  # allowed, only no main chat runs here
        open(p, "w").write(text.replace("report: brief", "report: none"))
        self.assertEqual(send(), 5)

    def test_a_brief_thread_starts_as_private_as_a_silent_one(self):
        self.profile("half", f"model: haiku\nfolder: {self.e.dir}\nreport: brief")
        self.assertEqual(self.run_rc("profiles").returncode, 0)
        self.assertIn(", brief)", self.e.run("start", "half"))
        args = self.launched("half")
        self.assertEqual(args[args.index("--disallowedTools") + 1], "SendMessage,Agent(reviewer)")
        rules = args[args.index("--append-system-prompt") + 1]
        self.assertIn("private but not secret", rules)
        self.assertNotIn("You are silent", rules)
        self.assertIn("AGENTIC_SILENT", open(os.path.join(self.e.threads, ".run", "half.sh")).read())

    def launched(self, name):
        """The claude arguments of the last launch of <name> (from its run script)."""
        script = open(os.path.join(self.e.threads, ".run", name + ".sh")).read()
        args = shlex.split(script.split("\nexec ", 1)[1])
        return args[[i for i, a in enumerate(args) if a.endswith("/claude")][0] + 1:]

    def test_the_start_task_comes_first_on_every_start_and_resume(self):
        self.profile("stock", f"model: haiku\nfolder: {self.e.dir}\neffort: medium\n"
                              "start: Take stock of the open deals.  # every time")
        self.profile("plain", f"model: haiku\nfolder: {self.e.dir}")
        self.assertIn("start: Take stock of the open deals.", self.run_rc("profiles").stdout)
        self.e.run("start", "stock")
        args = self.launched("stock")
        self.assertEqual(args[0], "Take stock of the open deals.")
        self.assertEqual(args[args.index("--effort") + 1], "medium")
        self.e.run("stop", "stock")
        self.e.run("resume", "stock")
        args = self.launched("stock")
        self.assertEqual(args[0], "Take stock of the open deals.")
        self.assertIn("--append-system-prompt", args)
        self.assertEqual(args[args.index("--effort") + 1], "medium")
        self.e.run("stop", "stock")
        self.e.run("start", "stock", "--", "price the helmet")
        self.assertEqual(self.launched("stock")[0], "First: Take stock of the open deals. Then: price the helmet")
        self.e.run("start", "plain")                                      # no start: waits at its prompt
        args = self.launched("plain")
        self.assertTrue(args[0].startswith("--"))
        self.assertEqual(args[args.index("--effort") + 1], "high")                  # the default
        self.e.run("stop", "plain")
        self.e.run("start", "plain", "--", "only this")
        self.assertEqual(self.launched("plain")[0], "only this")

    def test_threads_are_told_to_have_a_result_reviewed_silent_ones_are_not(self):
        self.profile("quiet", f"model: haiku\nfolder: {self.e.dir}\nreport: none")
        self.profile("loud", f"model: haiku\nfolder: {self.e.dir}")
        self.e.run("start", "builder", self.e.dir, "--", "build it")
        self.e.run("start", "loud")
        self.e.run("start", "quiet")
        text = lambda n: "\n".join(self.launched(n))
        for n in ("builder", "loud"):
            self.assertIn('subagent_type "reviewer"', text(n))
            self.assertNotIn("fable", text(n).lower())               # its model is named only in the agent's file
        args = self.launched("quiet")                                    # told nothing of it, and it can't call it
        self.assertEqual(args[args.index("--disallowedTools") + 1], "SendMessage,Agent(reviewer)")
        self.assertNotIn("reviewer", args[args.index("--append-system-prompt") + 1])
        # In the system prompt, once, and again on resume: it has to be there after the last compaction.
        for n in ("builder", "loud"):
            self.assertEqual(text(n).count('subagent_type "reviewer"'), 1)
            self.e.run("stop", n)
            self.e.run("resume", n)
            args = self.launched(n)
            self.assertIn('subagent_type "reviewer"', args[args.index("--append-system-prompt") + 1])

    def test_an_advisor_from_before_the_reviewer_does_not_come_back_on_resume(self):
        self.e.run("start", "old", self.e.dir, "--advisor", "sonnet")
        self.e.run("start", "new", self.e.dir, "--advisor", "sonnet")
        p = os.path.join(self.e.threads, "old.md")
        text = re.sub(r"(?m)^started: .*$", "started: 2026-12-15 12:00", open(p).read())
        open(p, "w").write(text)
        run = lambda n: open(os.path.join(self.e.threads, ".run", n + ".sh")).read()
        for n in ("old", "new"):
            self.e.run("stop", n)
            self.e.run("resume", n)
        self.assertIn(" CLAUDE_CODE_DISABLE_ADVISOR_TOOL=1 ", run("old"))
        self.assertNotIn("--settings", self.launched("old"))
        self.assertIn("advisor: off", open(p).read())
        self.assertIn("advisorModel", " ".join(self.launched("new")))      # chosen since then: stays

    def test_list_live_leaves_out_threads_stopped_over_a_day_ago(self):
        stamp = lambda days: time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() - days * 86400))
        for name, days in (("fresh", 0.5), ("ancient", 3), ("older", 9)):
            self.e.state(name, "s-" + name)
            p = os.path.join(self.e.threads, name + ".md")
            text = re.sub(r"(?m)^status: .*$", "status: stopped", open(p).read())
            text = re.sub(r"(?m)^updated: .*\n", "", text).replace("status: stopped\n", f"status: stopped\nupdated: {stamp(days)}\n", 1)
            open(p, "w").write(text)
        out = self.e.run("list", "--live")
        self.assertIn("fresh", out)
        self.assertNotIn("ancient", out)
        self.assertIn("and 2 stopped longer ago (`thread list`)", out)
        out = self.e.run("list")
        self.assertIn("ancient", out)
        self.assertNotIn("longer ago", out)

    def test_advisor_off_switches_the_tool_off_and_a_model_overrides_it(self):
        self.profile("quiet", f"model: haiku\nfolder: {self.e.dir}\nadvisor: off")
        self.profile("other", f"model: haiku\nfolder: {self.e.dir}\nadvisor: sonnet")
        self.profile("plain", f"model: haiku\nfolder: {self.e.dir}")
        self.profile("wrong", f"model: haiku\nfolder: {self.e.dir}\nadvisor: gpt")
        out = self.run_rc("profiles").stdout
        self.assertRegex(out, r"quiet .* advisor off +not started")
        self.assertIn("advisor 'gpt' is not one of off, fable, opus, sonnet", out)
        run = lambda n: open(os.path.join(self.e.threads, ".run", n + ".sh")).read()
        for n in ("quiet", "other", "plain"):
            self.e.run("start", n)
        self.assertIn(" CLAUDE_CODE_DISABLE_ADVISOR_TOOL=1 ", run("quiet"))
        self.e.run("stop", "quiet")
        self.e.run("resume", "quiet")                                     # again on resume
        self.assertIn(" CLAUDE_CODE_DISABLE_ADVISOR_TOOL=1 ", run("quiet"))
        args = self.launched("other")
        self.assertEqual(json.loads(args[args.index("--settings") + 1]), {"advisorModel": "sonnet"})
        self.assertNotIn("ADVISOR", run("other"))
        self.assertIn(" CLAUDE_CODE_DISABLE_ADVISOR_TOOL=1 ", run("plain"))       # nothing said: no advisor
        self.assertNotIn("--settings", self.launched("plain"))

    def test_plain_start_takes_effort_and_advisor_keeps_them_on_resume_and_logs_them(self):
        run = lambda n: open(os.path.join(self.e.threads, ".run", n + ".sh")).read()
        self.e.run("start", "--effort", "medium", "merger", self.e.dir, "opus", "--advisor", "off", "--", "merge")
        args = self.launched("merger")
        self.assertEqual(args[args.index("--effort") + 1], "medium")
        self.assertEqual(args[args.index("--model") + 1], "opus")
        self.assertIn(" CLAUDE_CODE_DISABLE_ADVISOR_TOOL=1 ", run("merger"))
        self.e.run("stop", "merger")
        self.e.run("resume", "merger")
        args = self.launched("merger")
        self.assertEqual(args[args.index("--effort") + 1], "medium")
        self.assertIn(" CLAUDE_CODE_DISABLE_ADVISOR_TOOL=1 ", run("merger"))
        self.e.run("start", "planner", self.e.dir, "fable", "--advisor", "sonnet")
        args = self.launched("planner")
        self.assertEqual(args[args.index("--effort") + 1], "high")                  # the default
        self.assertEqual(json.loads(args[args.index("--settings") + 1]), {"advisorModel": "sonnet"})
        self.e.run("start", "builder", self.e.dir)                        # no model, no effort: Opus on its own default
        args = self.launched("builder")
        self.assertEqual((args[args.index("--model") + 1], args[args.index("--effort") + 1]), ("opus", "medium"))
        self.assertIn(" CLAUDE_CODE_DISABLE_ADVISOR_TOOL=1 ", run("builder"))               # and no advisor
        self.assertNotIn("--settings", args)
        self.e.run("start", "thinker", self.e.dir, "opus", "--effort", "high")
        args = self.launched("thinker")
        self.assertEqual(args[args.index("--effort") + 1], "high")
        ev = [json.loads(l) for l in open(self.e.log)]
        starts = [(e["thread"], e["event"], e.get("effort"), e.get("advisor")) for e in ev if e["event"] in ("start", "resume")]
        self.assertIn(("merger", "start", "medium", "off"), starts)
        self.assertIn(("merger", "resume", "medium", "off"), starts)
        self.assertIn(("planner", "start", "high", "sonnet"), starts)
        self.assertNotEqual(self.run_rc("start", "x", self.e.dir, "--effort", "huge").returncode, 0)
        self.assertNotEqual(self.run_rc("start", "x", self.e.dir, "--advisor", "gpt").returncode, 0)

    def test_resume_takes_a_brief_as_its_first_message(self):
        """2026-12-09: `thread resume <name> "<brief>"` dropped the brief, and the thread sat at an empty prompt."""
        self.e.run("start", "merger", self.e.dir, "haiku", "--", "merge")
        self.e.run("stop", "merger")
        out = self.e.run("resume", "merger", "go on with the second half")
        self.assertIn("with the brief", out)
        args = self.launched("merger")
        self.assertEqual(args[0], "go on with the second half")
        self.e.run("stop", "merger")
        self.e.run("resume", "merger", "--", "and", "then", "stop")        # after --, words joined
        self.assertEqual(self.launched("merger")[0], "and then stop")
        self.e.run("stop", "merger")
        self.e.run("resume", "merger")                                    # none: waits at its prompt
        self.assertTrue(self.launched("merger")[0].startswith("--"))
        self.profile("stock", f"model: haiku\nfolder: {self.e.dir}\nstart: Take stock.")
        self.e.run("start", "stock")
        self.e.run("stop", "stock")
        self.e.run("resume", "stock", "price the helmet")                 # after the profile's start task
        self.assertEqual(self.launched("stock")[0], "First: Take stock. Then: price the helmet")

    def test_a_state_file_rewritten_without_front_matter_gets_it_back(self):
        """2026-11-26: a profile thread wrote its state file anew without the front matter, and the next
        `thread step` kept only `updated:`; the thread lost its profile, model and silence."""
        self.profile("quiet", f"model: haiku\nfolder: {self.e.dir}\nreport: none\nadvisor: off")
        self.e.run("start", "quiet")
        state = os.path.join(self.e.threads, "quiet.md")
        before = open(state).read().split("---\n")[1]
        with open(state, "w") as f:                                       # the thread's own Write
            f.write("## Goal\nnew goal\n\n## Now\nworking\n")
        env = dict(self.e.env, AGENTIC_THREAD="quiet")
        subprocess.run([sys.executable, THREAD, "step", "1/3", "next"], env=env, check=True, capture_output=True)
        text = open(state).read()
        for line in before.splitlines():
            if not line.startswith(("updated:", "progress:")):
                self.assertIn(line + "\n", text)
        self.assertIn("progress: 1/3 next\n", text)
        self.assertIn("## Goal\nnew goal\n", text)                       # its own text stays
        row = [t for t in json.loads(self.e.run("list", "--json")) if t["name"] == "quiet"][0]
        self.assertEqual((row["model"], row["report"], row["step"]), ("haiku", "none", None))   # silent again
        self.e.run("stop", "quiet")
        open(state, "w").write("## Goal\nagain\n")                      # clobbered while stopped
        self.e.run("resume", "quiet")
        run = open(os.path.join(self.e.threads, ".run", "quiet.sh")).read()
        self.assertIn("--append-system-prompt", run)                      # resumed as the profile
        self.assertIn("CLAUDE_CODE_DISABLE_ADVISOR_TOOL=1", run)
        self.e.run("rm", "quiet")
        self.assertFalse(os.path.exists(os.path.join(self.e.threads, ".run", "quiet.fm.json")))

    def test_a_profile_thread_answering_without_steps_is_idle_not_paused(self):
        self.silent_state(progress="")
        self.assertEqual(self.e.run("signal", "quiet"), "idle\t\tsilent\n")



class ProjectTest(ProfileTest):
    """Role profiles (`--profile`) and projects with a lead: the project paragraph, the cap and the note.
    `lead` is a stand-in that prints $LEAD_JSON's file; `claude agents` lists the sessions in agents.json."""

    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.e.dir, "repo")
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        self.common = os.path.realpath(os.path.join(self.repo, ".git"))
        self.lead_json = os.path.join(self.e.dir, "lead.json")
        self.agents = os.path.join(self.e.dir, "agents.json")
        self.set_project(None)
        with open(self.agents, "w") as f:
            f.write("[]")
        for tool, body in (("lead", f'cat "{self.lead_json}"'), ("claude", f'cat "{self.agents}"')):
            with open(os.path.join(self.bin, tool), "w") as f:
                f.write("#!/bin/sh\n" + body + "\n")
            os.chmod(os.path.join(self.bin, tool), 0o755)
        self.profile("lead", "model: opus\nfolder: ~\neffort: high\nadvisor: off\nstart: Run lead status.",
                     "You are the lead thread of one project.")

    def set_project(self, name, max_threads=5):
        data = ({"project": name, "file": "/x/projects/demo/project.md", "lead": f"{name}-lead",
                 "integration": "integration", "max_threads": max_threads, "push": "lead", "common": self.common}
                if name else {"project": None, "common": self.common})
        with open(self.lead_json, "w") as f:
            json.dump(data, f)

    def live(self, *names, folder=None):
        """State files for running threads in the repo, listed as idle sessions by `claude agents`."""
        rows = []
        for n in names:
            self.e.state(n, "s-" + n)
            self.move(n, folder or self.repo)
            rows.append({"sessionId": "s-" + n, "state": "idle"})
        with open(self.agents, "w") as f:
            json.dump(rows, f)

    def move(self, name, folder):
        st = os.path.join(self.e.threads, name + ".md")
        text = open(st).read().replace("folder: /tmp", f"folder: {folder}")
        with open(st, "w") as f:
            f.write(text)

    def fm(self, name):
        text = open(os.path.join(self.e.threads, name + ".md")).read().split("---\n")[1]
        return dict(l.split(": ", 1) for l in text.splitlines() if ": " in l)

    def test_role_profile_start_and_resume(self):
        r = self.run_rc("start", "demo-lead", self.repo, "--profile", "lead", "--", "take stock")
        self.assertEqual(r.returncode, 0, r.stderr)
        fm = self.fm("demo-lead")
        self.assertEqual((fm["profile"], fm["model"], fm["effort"], fm["folder"]),
                         ("lead", "opus", "high", self.repo))
        args = self.launched("demo-lead")
        self.assertEqual(args[0], "First: Run lead status. Then: take stock")
        prompt = args[args.index("--append-system-prompt") + 1]
        self.assertIn("You are the lead thread of one project.", prompt)
        self.assertIn("You are thread 'demo-lead'", prompt)
        self.assertIn("demo-lead not started".replace(" not started", ""), self.run_rc("profiles").stdout)
        self.e.run("stop", "demo-lead")
        self.e.run("resume", "demo-lead")
        args = self.launched("demo-lead")
        self.assertIn("You are the lead thread", args[args.index("--append-system-prompt") + 1])
        self.assertEqual(args[args.index("--model") + 1], "opus")
        self.assertIn("CLAUDE_CODE_DISABLE_ADVISOR_TOOL=1", open(os.path.join(self.e.threads, ".run",
                                                                             "demo-lead.sh")).read())
        r = self.run_rc("start", "x-lead", self.repo, "--profile", "lead", "--effort", "low")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("come from", r.stderr)
        self.assertNotEqual(self.run_rc("start", "x", self.repo, "--profile", "nosuch").returncode, 0)

    def test_project_paragraph_for_builders_not_the_lead(self):
        self.set_project("demo")
        self.e.run("start", "demo-ui", self.repo, "haiku", "--", "build the menu")
        brief = self.launched("demo-ui")[0]
        self.assertTrue(brief.startswith("build the menu"))
        self.assertTrue(brief.endswith("(AskUserQuestion in your window, `thread ask` while they are away)."), brief[-200:])
        self.assertIn("run by the lead thread 'demo-lead'", brief)
        self.assertIn("SendMessage to its thread name", brief)
        self.assertIn("Where the lead's brief or the project file's Decisions say otherwise", brief)
        self.e.run("stop", "demo-ui")
        self.e.run("resume", "demo-ui")
        args = self.launched("demo-ui")
        self.assertIn("run by the lead thread", args[args.index("--append-system-prompt") + 1])
        self.e.run("start", "demo-lead", self.repo, "--profile", "lead")
        args = self.launched("demo-lead")
        self.assertNotIn("run by the lead thread", " ".join(args))
        self.set_project(None)
        self.e.run("start", "other", self.repo, "haiku", "--", "plain work")
        self.assertNotIn("run by the lead thread", " ".join(self.launched("other")))

    def test_cap_refuses_the_sixth_builder(self):
        self.set_project("demo")
        self.live("demo-a", "demo-b", "demo-c", "demo-d", "demo-e", "demo-lead")
        r = self.run_rc("start", "demo-f", self.repo, "haiku", "--", "x")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("5 building threads already run in project demo", r.stderr)
        self.assertIn("--force on the owner's word", r.stderr)
        r = self.run_rc("start", "demo-f", self.repo, "haiku", "--force", "--", "x")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.set_project("demo", max_threads=6)
        self.e.state("demo-g", "s-demo-g", status="stopped")
        self.move("demo-g", self.repo)
        self.set_project("demo", max_threads=5)
        r = self.run_rc("resume", "demo-g")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.run_rc("resume", "demo-g", "--force").returncode, 0)

    def test_note_on_the_third_thread_without_a_lead(self):
        self.live("one")
        r = self.run_rc("start", "two", self.repo, "haiku", "--", "x")
        self.assertNotIn("Note:", r.stdout)
        self.live("one", "two")
        r = self.run_rc("start", "three", self.repo, "haiku", "--", "x")
        self.assertIn("Note: 3 threads now work in " + self.repo, r.stdout)
        self.assertIn("lead start <project>", r.stdout)
        plain = os.path.join(self.e.dir, "plain")
        os.makedirs(plain)
        with open(self.lead_json, "w") as f:
            f.write("{}")
        self.live("p1", "p2", folder=plain)
        r = self.run_rc("start", "p3", plain, "haiku", "--", "x")
        self.assertNotIn("Note:", r.stdout)



# ProjectTest reuses ProfileTest's setup and helpers, not its tests.
for _n in [n for n in vars(ProfileTest) if n.startswith("test_")]:
    setattr(ProjectTest, _n, None)


RESULTS_BIN = os.path.join(os.path.dirname(THREAD), "results")


def write_tool(sec, tid, path):
    return {"type": "assistant", "timestamp": iso(sec),
            "message": {"id": f"m-{tid}", "content": [{"type": "tool_use", "id": tid, "name": "Write",
                                                        "input": {"file_path": path, "content": "x"}}]}}


class ResultCardTest(unittest.TestCase):
    """Result cards in <HOME>/Notes/Results: written at a done stop, one per thread session."""

    def setUp(self):
        self.e = Env()
        self.e.state("demo", "s-demo", progress="3/3 done")
        self.vault = os.path.join(self.e.dir, "Notes")
        self.results_dir = os.path.join(self.vault, "Results")
        self.scratch = tempfile.mkdtemp(prefix="thread-scratch-")      # under /tmp: short-lived
        self.pdf = os.path.join(self.scratch, "report.pdf")
        with open(self.pdf, "wb") as f:
            f.write(b"%PDF-1.4 demo")

    def tearDown(self):
        self.e.close()
        shutil.rmtree(self.scratch, ignore_errors=True)

    def card(self, name=None):
        d = self.results_dir
        cards = sorted(f for f in os.listdir(d) if f.endswith(".md")) if os.path.isdir(d) else []
        if name:
            cards = [f for f in cards if name in f]
        self.assertLessEqual(len(cards), 1)
        return open(os.path.join(d, cards[0])).read() if cards else None

    def results(self, *args):
        r = subprocess.run([sys.executable, RESULTS_BIN, *args], capture_output=True, text=True, env=self.e.env)
        return r.stdout

    def test_a_done_stop_writes_the_card_with_the_answer_and_copies_scratch_files(self):
        text = f"**Done:** the report is ready.\n`{self.pdf}`\n\nDetails: [the PDF]({self.pdf}), tool at {THREAD}."
        tp = self.e.transcript("s-demo", [prompt(0), answer(5, "working on it"), answer(60, text)])
        self.assertEqual(self.e.run("signal", "demo", "--transcript", tp), "done\t3/3\t\n")   # output unchanged
        c = self.card()
        self.assertIn("type: result\nthread: demo\n", c)
        self.assertIn("read: false", c)
        self.assertIn('summary: "Done: the report is ready."', c)
        self.assertIn("**Done:** the report is ready.", c)
        self.assertNotIn("working on it", c)
        sub = os.listdir(os.path.join(self.results_dir, "files"))[0]
        copied = os.path.join(self.results_dir, "files", sub, "report.pdf")
        self.assertEqual(open(copied, "rb").read(), b"%PDF-1.4 demo")
        rel = os.path.relpath(copied, self.vault)
        self.assertIn(f"[[{rel}|report.pdf]]\n", c)                     # the path in backticks became a link
        self.assertIn(f"[the PDF]({rel})", c)                             # a markdown link target too
        self.assertNotIn(f"`{self.pdf}`\n", c.split("## Files")[0])
        self.assertIn(f"(file://{os.path.abspath(THREAD)})", c)           # durable, outside the vault: linked
        self.assertEqual(self.results("count").strip(), "1")

    def done_card(self, name, *paths, goal="demo"):
        self.e.state(name, "s-" + name, progress="3/3 done")
        if goal != "demo":
            st = os.path.join(self.e.threads, name + ".md")
            text = open(st).read().replace("## Goal\ndemo", "## Goal\n" + goal)
            with open(st, "w") as f:
                f.write(text)
        text = "**Done:** see the files.\n" + "\n".join(f"`{p}`" for p in paths)
        tp = self.e.transcript("s-" + name, [prompt(0), answer(60, text)])
        self.e.run("signal", name, "--transcript", tp)
        return self.card(name)

    def copied(self):
        d = os.path.join(self.results_dir, "files")
        return sorted(f for _, _, fs in os.walk(d) for f in fs) if os.path.isdir(d) else []

    def put(self, folder, name, mode=0o644):
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        with open(path, "w") as f:
            f.write("x")
        os.chmod(path, mode)
        return path

    def test_a_recovery_phrase_from_downloads_is_never_copied_into_the_vault(self):
        # 2026-12-17: a security thread named a secret file in Downloads; the card copied it into the
        # synced vault. Both rules stop it now: the name looks secret, and the thread is about security.
        pdf = self.put(os.path.join(self.e.dir, "Downloads"), "mail-recovery-phrase.pdf")
        c = self.done_card("account-security", pdf)
        self.assertEqual(self.copied(), [])
        self.assertIn("not copied (looks sensitive): `mail-recovery-phrase.pdf`", c)
        c = self.done_card("demo", pdf)                                     # any thread
        self.assertEqual(self.copied(), [])
        self.assertIn("not copied (looks sensitive): `mail-recovery-phrase.pdf`", c)

    def test_secret_looking_names_and_owner_only_files_stay_out(self):
        names = ["api-token.txt", "Backup-Codes.txt", "server.pem", "db.kdbx", ".env", "notes.gpg", "my-2FA.png",
                 "vault-export.json", "seed.txt", "passwords.csv", "credentials.json", "cert.p12", "id.key",
                 "mail_backup_code.txt", "backup.codes.pdf", "BackupCodes.txt", "passphrase.txt", "phone-passcode.txt",
                 "github_mfa.txt"]
        paths = [self.put(self.scratch, n) for n in names]
        paths.append(self.put(self.scratch, "plain.txt", 0o600))           # only its owner may read it
        paths.append(self.put(os.path.join(self.e.dir, ".config", "tool"), "settings.json"))
        paths.append(self.put(os.path.join(self.e.dir, "temp", "old-keys"), "dump.json"))   # a folder named so
        c = self.done_card("demo", *paths)
        self.assertEqual(self.copied(), [])
        for p in paths:
            self.assertIn(f"not copied (looks sensitive): `{os.path.basename(p)}`", c)

    def test_downloads_files_are_linked_by_path_not_copied(self):
        pic = self.put(os.path.join(self.e.dir, "Downloads"), "photo.jpg")
        c = self.done_card("demo", pic, self.pdf)
        self.assertEqual(self.copied(), ["report.pdf"])                     # the scratch file still is copied
        self.assertIn(f"(file://{pic}) `~/Downloads/photo.jpg` (not copied: Downloads files stay there)", c)

    def test_a_security_thread_copies_nothing(self):
        for name, goal in [("security-review", "demo"), ("account-recovery", "demo"), ("helper", "Check the incident")]:
            c = self.done_card(name, self.pdf, goal=goal)
            self.assertEqual(self.copied(), [], name)
            self.assertIn(f"(file://{self.pdf})", c)
            self.assertIn("(not copied: security thread)", c)
        self.done_card("site", self.pdf, goal="Set up the admin password and the backup")    # merely mentions one
        self.assertEqual(self.copied(), ["report.pdf"])

    def test_what_the_thread_showed_the_owner_is_on_its_card(self):
        env = dict(self.e.env, PATH=self.scratch + ":" + os.environ["PATH"])
        open(os.path.join(self.scratch, "notify-send"), "w").write("#!/bin/sh\n")
        os.chmod(os.path.join(self.scratch, "notify-send"), 0o755)
        for t in (self.pdf, "https://example.org/x"):
            subprocess.run([sys.executable, THREAD, "present", "demo", t], capture_output=True, env=env, check=True)
        tp = self.e.transcript("s-demo", [prompt(0), answer(60, "Done: see the report.")])
        self.e.run("signal", "demo", "--transcript", tp)
        files = self.card().split("## Files")[1]
        self.assertRegex(files, r"\[\[Results/files/[^|]+/report.pdf\|report.pdf\]\] \(copied from `[^`]+`\) \(shown to the owner\)")
        self.assertIn("- [https://example.org/x](https://example.org/x) (shown to the owner)", files)

    def test_a_pause_or_a_look_by_hand_writes_no_card(self):
        tp = self.e.transcript("s-demo", [prompt(0), answer(5, "half way")])
        self.e.run("step", "demo", "1/3", "building")
        self.e.run("signal", "demo", "--transcript", tp)
        self.e.run("step", "demo", "3/3", "done")
        self.e.run("signal", "demo")
        self.assertIsNone(self.card())

    def test_same_answer_changes_nothing_and_a_new_one_goes_on_top_unread(self):
        tp = self.e.transcript("s-demo", [prompt(0), answer(5, "First result.")])
        self.e.run("signal", "demo", "--transcript", tp)
        self.results("read", "demo")
        before = self.card()
        self.assertIn("read: true", before)
        self.e.run("signal", "demo", "--transcript", tp)                  # the same stop again
        self.assertEqual(self.card(), before)
        tp = self.e.transcript("s-demo", [prompt(0), answer(5, "First result."), prompt(100),
                                          answer(105, "Second result.")])
        self.e.run("signal", "demo", "--transcript", tp)
        c = self.card()
        self.assertIn("read: false", c)
        self.assertLess(c.index("Second result."), c.index("## Earlier results"))
        self.assertLess(c.index("## Earlier results"), c.index("> First result."))
        self.assertIn('summary: "Second result."', c)

    def test_an_archived_card_stays_there_until_a_new_answer_brings_it_back(self):
        tp = self.e.transcript("s-demo", [prompt(0), answer(60, "First answer.")])
        self.e.run("signal", "demo", "--transcript", tp)
        self.results("archive", "demo")
        self.assertIsNone(self.card())
        self.e.run("signal", "demo", "--transcript", tp)                    # the same answer: nothing new
        self.assertIsNone(self.card())
        tp = self.e.transcript("s-demo", [prompt(0), answer(60, "First answer."), prompt(90), answer(120, "Second one.")])
        self.e.run("signal", "demo", "--transcript", tp)
        c = self.card()
        self.assertIn("read: false", c)
        self.assertIn("Second one.", c)
        self.assertIn("First answer.", c)                                  # below, as an earlier result
        self.assertEqual(os.listdir(os.path.join(self.results_dir, "Archive")), [])

    def test_a_building_threads_step_is_on_file_but_not_unread(self):
        local = os.path.join(self.e.dir, "bin")
        os.makedirs(local)
        with open(os.path.join(local, "lead"), "w") as f:
            f.write("""#!/bin/sh\n[ "$1" = project ] && echo '{"project": "game", "lead": "game-lead"}'\n""")
        os.chmod(os.path.join(local, "lead"), 0o755)
        self.e.env["PATH"] = local + os.pathsep + self.e.env["PATH"]
        for name, step in (("game-ui", True), ("game-lead", False), ("own-job", False)):
            self.e.state(name, "s-" + name, progress="3/3 done")
            tp = self.e.transcript("s-" + name, [prompt(0), answer(60, "Step landed.")])
            self.e.run("signal", name, "--transcript", tp)
            self.assertEqual("kind: step" in self.card(name), step)
            self.assertIn("read: true" if step else "read: false", self.card(name))
        self.assertEqual(self.results("count"), "2\n")

    def test_a_short_follow_up_keeps_the_files_and_links_of_the_first_answer(self):
        first = f"Report ready.\n`{self.pdf}`"
        tp = self.e.transcript("s-demo", [prompt(0), answer(5, first)])
        self.e.run("signal", "demo", "--transcript", tp)
        tp = self.e.transcript("s-demo", [prompt(0), answer(5, first), prompt(100, "thanks"), answer(105, "Yes.")])
        self.e.run("signal", "demo", "--transcript", tp)
        c = self.card()
        self.assertIn('summary: "Yes."', c)
        self.assertIn("report.pdf|report.pdf]]", c.split("## Files")[1])           # still listed
        self.assertIn("> [[Results/files/", c.split("## Earlier results")[1])      # earlier text keeps its link

    def test_files_are_vault_notes_it_wrote_not_code_or_claude_md(self):
        note = os.path.join(self.vault, "Area", "Plan.md")
        code = os.path.join(self.vault, "Homelab", "deploy", "x", "run.md")
        rules = os.path.join(self.vault, "Area", "CLAUDE.md")
        for p in (note, code, rules):
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w").write("x")
        tp = self.e.transcript("s-demo", [prompt(0), write_tool(2, "w1", note), write_tool(3, "w2", code),
                                          write_tool(4, "w3", rules), answer(5, "Wrote the plan.")])
        self.e.run("signal", "demo", "--transcript", tp)
        files = self.card().split("## Files")[1].split("## Thread")[0]
        self.assertEqual(files.strip(), "- [[Area/Plan|Plan]]")

    def test_results_lists_unread_first_and_marks_read(self):
        self.e.state("other", "s-other", progress="1/1 done")
        self.e.run("signal", "demo", "--transcript", self.e.transcript("s-demo", [prompt(0), answer(5, "Demo out.")]))
        self.e.run("signal", "other", "--transcript", self.e.transcript("s-other", [prompt(0), answer(9, "Other out.")]))
        lines = self.results().splitlines()
        self.assertIn("2 unread results", lines[0])
        self.assertIn("Other out.", lines[1])                             # newest first
        self.results("read", "1")
        self.assertEqual(self.results("count").strip(), "1")
        self.assertIn("(read)", self.results("--all").splitlines()[-1])
        self.assertEqual(json.loads(self.results("--json"))[0]["thread"], "demo")


def usage(sec, rid, text="ok", advisor=False):
    """An assistant entry with token usage (priced by claude-usage), optionally with one advisor call."""
    u = {"input_tokens": 1000, "output_tokens": 1000}
    if advisor:
        u["iterations"] = [{"type": "advisor_message", "model": "claude-fable-5-2", "input_tokens": 5000,
                            "output_tokens": 200}]
    return {"type": "assistant", "timestamp": iso(sec), "requestId": rid,
            "message": {"id": rid, "model": "claude-opus-5-5", "usage": u, "content": [{"type": "text", "text": text}]}}


class WeekTest(unittest.TestCase):
    """thread week: per thread its cost, stops, the owner's own prompts and the main chat's relays."""

    def setUp(self):
        self.e = Env()
        main = os.path.join(self.e.dir, "data", "agentic", "main")
        self.main_dir = os.path.join(self.e.dir, ".claude", "projects", re.sub(r"[/.]", "-", main))
        os.makedirs(self.main_dir)

    def tearDown(self):
        self.e.close()

    def main_transcript(self, session, entries):
        with open(os.path.join(self.main_dir, session + ".jsonl"), "w") as f:
            for x in entries:
                f.write(json.dumps(x) + "\n")

    def week(self, *extra):
        return json.loads(self.e.run("week", "--since", "2026-01-05", "--until", "2026-01-06", "--json", *extra))

    def test_owner_relay_brief_and_code_are_told_apart(self):
        self.e.state("demo", "s1")
        self.main_transcript("m1", [
            prompt(0, "build the demo please"),
            bash(10, "t1", "thread send demo \"Owner, word for word: make it red\""), result(11, "t1", ""),
            prompt(100, "[inbox, from code] Mon 11:00 [needs] thread: 'demo': needs: look at it"),
            prompt(200, "progress"),
            usage(201, "m-r1"),
        ])
        self.e.transcript("s1", [
            prompt(5, "Goal: build the demo. (You are thread 'demo', started by the main chat.)"),
            usage(6, "r1", advisor=True),
            prompt(20, "Owner, word for word: make it red"), usage(25, "r2"),
            prompt(300, "also make it blue"), usage(310, "r3"),
            prompt(400, "[Request interrupted by user]"),
            prompt(401, "no, green"), usage(410, "r4"),
            prompt(420, "Answers from the owner: yes"), usage(430, "r5"),
        ])
        self.e.events([
            {"thread": "demo", "session": "s1", "event": "start", "ts": 0},
            {"thread": "demo", "session": "s1", "event": "stop", "label": "needs", "ts": 50},
            {"thread": "demo", "session": "s1", "event": "stop", "label": "paused 1/2", "ts": 450},
            {"thread": "demo", "session": "s1", "event": "stop", "label": "done", "ts": 500},
        ])
        w = self.week()
        r = {t["thread"]: t for t in w["threads"]}["demo"]
        self.assertEqual(r["owner"], 2)                       # blue and green; not the brief, relay or answers
        self.assertEqual(r["relays"], 1)
        self.assertEqual(r["stops"], {"needs": 1, "paused": 1, "done": 1})
        self.assertEqual(r["advisor_calls"], 1)
        self.assertEqual(r["sessions"], 1)
        self.assertFalse(r["logged"])                         # no effort in the events: the default then
        self.assertGreater(r["dollars"], 0)
        self.assertEqual(w["main"]["owner"], 2)               # the ask and "progress", not the inbox line
        self.assertEqual(w["main"]["inbox_lines"], {"needs": 1})
        self.assertEqual(w["main"]["relays_out"], 1)
        self.assertEqual(w["total"]["advisor_calls"], 1)
        self.assertIn("demo", self.e.run("week", "--since", "2026-01-05", "--until", "2026-01-06"))

    def test_a_profile_start_task_typed_again_on_resume_is_no_owner_prompt(self):
        """consult 2026-12-01: a resume types the profile's start task into a session with earlier prompts, so it
        is not the session's first message; it counted as an owner prompt."""
        profiles = os.path.join(self.e.dir, "data", "agentic", "profiles")
        os.makedirs(profiles)
        with open(os.path.join(profiles, "stock.md"), "w") as f:
            f.write(f"---\nmodel: haiku\nfolder: {self.e.dir}\nstart: Take stock of the open deals.\n---\nDeals.\n")
        for name, sid, extra in (("stock", "s1", ""), ("hush", "s2", "report: none\n")):
            with open(os.path.join(self.e.threads, name + ".md"), "w") as f:
                f.write(f"---\nname: {name}\nfolder: /tmp\nmodel: haiku\nstatus: running\nprofile: stock\n{extra}"
                        f"session: {sid}\n---\n\n## Goal\nx\n")
            self.e.transcript(sid, [prompt(0, "Take stock of the open deals."), usage(5, sid + "r1"),
                                    prompt(100, "buy the lamp"), usage(105, sid + "r2"),
                                    prompt(5002, "Take stock of the open deals."), usage(5010, sid + "r3"),
                                    prompt(5060, "and the chair"), usage(5070, sid + "r4")])
        self.e.events([{"thread": n, "session": s, "event": ev, "ts": t}
                       for n, s in (("stock", "s1"), ("hush", "s2")) for ev, t in (("start", 0), ("resume", 5000))])
        rows = {t["thread"]: t for t in self.week()["threads"]}
        self.assertEqual(rows["stock"]["owner"], 2)          # the lamp and the chair, not the start task twice
        self.assertEqual(rows["hush"]["owner"], 2)           # no words kept: told by the resume's time

    def test_window_and_private_threads(self):
        with open(os.path.join(self.e.threads, "quiet.md"), "w") as f:
            f.write("---\nname: quiet\nfolder: /tmp\nmodel: opus\nstatus: running\nreport: none\n"
                    "session: s2\n---\n\n## Goal\nx\n")
        self.e.transcript("s2", [prompt(10, "secret words of a silent thread"), usage(20, "q1"),
                                 prompt(200000, "a later day"), usage(200010, "q2")])
        w = self.week()
        r = {t["thread"]: t for t in w["threads"]}["quiet"]
        self.assertTrue(r["private"])
        self.assertEqual(r["owner"], 1)                       # only the prompt inside the window
        cache = os.path.join(self.e.dir, "cache", "agentic", "week")
        words = "".join(open(os.path.join(cache, f)).read() for f in os.listdir(cache))
        self.assertNotIn("secret", words)                     # a silent thread's words are never kept
        again = self.week()                                   # from the cache: the same numbers
        self.assertEqual({t["thread"]: t["dollars"] for t in again["threads"]},
                         {t["thread"]: t["dollars"] for t in w["threads"]})

    def test_a_session_continued_in_a_second_file_counts_once(self):
        """consult 2026-12-15: a continued session's new file copies the old entries with their times, and one main
        chat session in two files counted its prompts and dollars twice."""
        first = [prompt(0, "first ask"), usage(5, "m-r1"), prompt(60, "second ask"), usage(65, "m-r2")]
        self.main_transcript("m1", first)
        os.utime(os.path.join(self.main_dir, "m1.jsonl"), (T0 + 100, T0 + 100))
        one = self.week()["main"]
        self.main_transcript("m2", first + [prompt(120, "third ask"), usage(125, "m-r3")])
        os.utime(os.path.join(self.main_dir, "m2.jsonl"), (T0 + 200, T0 + 200))
        both = self.week()["main"]
        self.assertEqual((one["owner"], both["owner"]), (2, 3))
        self.assertAlmostEqual(both["dollars"], one["dollars"] * 1.5, delta=0.011)     # rounded to cents

    def test_the_away_note_and_an_owners_decisions_relay_are_no_owner_prompts(self):
        self.e.state("demo", "s1")
        self.e.transcript("s1", [
            prompt(5, "brief (You are thread 'demo')"), usage(6, "r1"),
            prompt(100, "The owner is away (the screen is locked) and did not answer your questions in this window, "
                        "so the dialog was closed. Send the same questions with `thread ask` now"), usage(105, "r2"),
            prompt(200, "Owner's decisions on the plan, asked in the main chat: A, then B"), usage(205, "r3"),
            prompt(300, "make it blue please"), usage(305, "r4")])
        self.e.events([{"thread": "demo", "session": "s1", "event": "start", "ts": 0}])
        self.assertEqual({t["thread"]: t for t in self.week()["threads"]}["demo"]["owner"], 1)

    def test_work_time_never_exceeds_wall_time(self):
        """consult 2026-12-15: "82 h 48" of work in "1 h 32" of wall time."""
        self.e.state("demo", "s1")
        talk = lambda sec: {"type": "assistant", "timestamp": iso(sec), "message": {"content": [
            {"type": "text", "text": "x"}]}}
        self.e.transcript("s1", [prompt(0, "go"), talk(10), result(20000, "t1", "ok"), talk(20010),
                                 usage(30000, "r1"), usage(30060, "r2")])
        r = {t["thread"]: t for t in self.week()["threads"]}["demo"]
        self.assertEqual(r["wall"], 60)
        self.assertEqual(r["work"], 60)


class ConsultTest(WeekTest):
    """thread consult: the pack with the owner's words and tags, closing with decisions, the next pack's check."""

    def consult(self, *args):
        return self.e.run("consult", *args)

    def pack(self, day):
        with open(os.path.join(self.e.dir, "data", "agentic", "consult", day + ".md")) as f:
            return f.read()

    def test_pack_close_and_next_pack(self):
        self.e.state("demo", "s1")
        with open(os.path.join(self.e.threads, "quiet.md"), "w") as f:
            f.write("---\nname: quiet\nfolder: /tmp\nmodel: opus\nstatus: running\nreport: none\n"
                    "session: s2\n---\n\n## Goal\nx\n")
        self.main_transcript("m1", [
            prompt(0, "progress?"), usage(5, "m-r1", "Two threads run."),
            prompt(60, "show me the render"), usage(65, "m-r2", "Opening it."),
            prompt(120, "[Request interrupted by user]"),
            prompt(121, "that is the wrong file"), usage(125, "m-r3"),
            prompt(200, "[test from a thread] just answer ok"),
        ])
        self.e.transcript("s1", [prompt(5, "brief (You are thread 'demo')"), usage(6, "r1"),
                                 prompt(300, "make it blue please"), usage(310, "r2")])
        self.e.transcript("s2", [prompt(10, "secret words of a silent thread"), usage(20, "q1")])
        self.e.events([{"thread": "demo", "session": "s1", "event": "start", "ts": 0}])
        out = self.consult("--since", "2026-01-05", "--until", "2026-01-06")
        self.assertIn("Local only", out)
        p = self.pack("2026-01-06")
        self.assertIn("[progress] progress?", p)
        self.assertIn("answer: Two threads run.", p)
        self.assertIn("[show] show me the render", p)
        self.assertIn("[correction] that is the wrong file", p)          # an interrupt came just before
        self.assertIn("make it blue please", p)                         # typed in a thread
        self.assertNotIn("just answer ok", p)                           # a [tagged] line is code
        self.assertNotIn("secret", p)
        self.assertIn("this one is the baseline", p)
        with open(os.path.join(self.e.dir, "decisions.json"), "w") as f:
            json.dump({"file": "consults/2026-01-06.md", "decisions": [
                {"text": "push progress", "metric": "progress_asks_per_day", "expect": "down", "answer": "yes"}]}, f)
        with self.assertRaises(AssertionError):                         # an unknown metric is refused
            self.consult("--close", os.path.join(self.e.dir, "nope.json"))
        self.assertIn("1 decision", self.consult("--close", os.path.join(self.e.dir, "decisions.json")))
        last = json.loads(self.consult("--last"))
        self.assertEqual(last["decisions"][0]["baseline"], 1.0)         # one progress ask in one day
        self.consult("--until", "2026-01-07")                           # starts where the last one ended
        p2 = self.pack("2026-01-07")
        self.assertIn("Previous consult: 2026-01-06", p2)
        self.assertIn("push progress (owner: yes). Metric `progress_asks_per_day`: 1.0 then, 0.0 now", p2)
        self.assertNotIn("progress?", p2)

    def test_a_headed_prompt_from_a_file_is_a_relay(self):
        """consult 2026-12-21: `thread send demo "$(cat file)"` leaves no words to match, only the head tells."""
        self.e.state("demo", "s1")
        self.e.state("other", "s3")
        self.main_transcript("m1", [prompt(0, "build it"), bash(10, "t1", 'thread send demo "$(cat /tmp/p.txt)"'),
                                    result(11, "t1", "")])
        self.e.transcript("s1", [prompt(12, "From the main chat: make the door wider"), usage(13, "r1"),
                                 prompt(50, "other: the hinge is done"), usage(51, "r2"),
                                 prompt(80, "From another Claude session: the paint is dry"), usage(81, "r3"),
                                 prompt(300, "make it blue please"), usage(310, "r4")])
        r = {t["thread"]: t for t in self.week()["threads"]}["demo"]
        self.assertEqual(r["owner"], 1)
        self.consult("--since", "2026-01-05", "--until", "2026-01-06")
        p = self.pack("2026-01-06")
        self.assertIn("make it blue please", p)
        for relay in ("door wider", "hinge", "paint is dry"):
            self.assertNotIn(relay, p)

    def test_the_closing_record_travels_with_the_repo(self):
        """consult 2026-12-21: the record stayed on the machine that closed, and the other one's pack found none."""
        repo = os.path.join(self.e.dir, "Projects", "agentic-workflow", "consults")
        local = os.path.join(self.e.dir, "data", "agentic", "consult", "consults.json")
        self.e.state("demo", "s1")
        self.main_transcript("m1", [prompt(0, "progress?"), usage(5, "m-r1", "Two threads run.")])
        dec = os.path.join(self.e.dir, "decisions.json")
        with open(dec, "w") as f:
            json.dump({"file": "consults/2026-01-06.md", "decisions": [
                {"text": "push progress", "metric": "progress_asks_per_day", "expect": "down", "answer": "yes"}]}, f)
        self.consult("--since", "2026-01-05", "--until", "2026-01-06")
        self.assertIn("only this machine", self.consult("--close", dec))    # no repo here: said, not made
        self.assertFalse(os.path.exists(repo))
        os.makedirs(repo)
        self.assertIn("commit it", self.consult("--close", dec))
        rec = json.load(open(os.path.join(repo, "2026-01-06.json")))
        self.assertEqual(rec, json.load(open(local))[0])
        self.assertEqual(len(json.load(open(local))), 1)
        os.remove(local)                                                    # the other machine: only the repo
        open(os.path.join(repo, "2026-01-07.json"), "w").write("{broken")
        self.assertEqual(json.loads(self.consult("--last"))["date"], "2026-01-06")
        self.consult("--until", "2026-01-08")
        p = self.pack("2026-01-08")
        self.assertIn("Previous consult: 2026-01-06", p)
        self.assertIn("push progress (owner: yes). Metric `progress_asks_per_day`: 1.0 then, 0.0 now", p)
        # An older list here doesn't hide the newer record from the repo.
        with open(local, "w") as f:
            json.dump([dict(rec, date="2026-01-02", until=rec["until"] - 4 * 86400)], f)
        self.assertEqual(json.loads(self.consult("--last"))["date"], "2026-01-06")

    def test_the_headline_counts_wakes_the_limit_held_back_once_each(self):
        log = os.path.join(self.e.dir, "state", "agentic", "inbox.wake.log")
        os.makedirs(os.path.dirname(log), exist_ok=True)
        with open(log, "w") as f:
            f.write("2026-01-05 12:00:00 [needs] \"'demo': needs: one\": skipped: wake limit (3 in 10 min)\n"
                    "2026-01-05 12:01:00 [needs] \"'demo': needs: one\": flush: skipped: wake limit (3 in 10 min)\n"
                    "2026-01-05 12:02:00 [needs] \"'demo': needs: two\": flush: skipped: wake limit (4 in 10 min)\n"
                    "2026-01-05 12:03:00 [needs] \"'demo': needs: two\": woken\n"
                    "2026-01-07 12:00:00 [needs] \"'demo': needs: later\": skipped: wake limit (3 in 10 min)\n")
        self.consult("--since", "2026-01-05", "--until", "2026-01-06")
        self.assertIn("| wake_limit_skips_per_day | 2.0 |", self.pack("2026-01-06"))

    def test_relays_ratings_and_timed_instructions_are_tagged_right(self):
        self.e.state("demo", "s1")
        self.main_transcript("m1", [
            prompt(0, "are you dumb? the script is right there"), usage(5, "m-r1"),
            prompt(60, "this result is really bad, maybe a 2/10"), usage(65, "m-r2"),
            prompt(120, "check on it in 2 minutes and tell me the progress"), usage(125, "m-r3"),
            prompt(180, "Version 2/10 of the plan reads fine"), usage(185, "m-r4"),
        ])
        self.e.transcript("s1", [prompt(5, "brief (You are thread 'demo')"), usage(6, "r1"),
                                 prompt(300, 'Owner, word for word: "continue". Note from main-chat: go on'),
                                 usage(310, "r2"),
                                 prompt(400, 'Owner, word for word: "continue". Note from main-chat: go on now'),
                                 usage(410, "r3"), prompt(500, "make it blue please"), usage(510, "r4"),
                                 # a lead's and the main chat's own words, sent the same to several threads
                                 prompt(600, "demo-lead: PAUSE. The cap is passed, stop at a safe point."),
                                 usage(610, "r5"),
                                 prompt(700, "demo-lead: PAUSE. The cap is passed, stop at a safe point."),
                                 usage(710, "r6"),
                                 prompt(800, "demo-lead here. Steps 3 and 4 are yours now."), usage(810, "r7"),
                                 prompt(900, "main-chat: the laptop shuts down at 09:40."), usage(910, "r8"),
                                 prompt(1000, "From the PC main chat (demo-pc): messaging test"), usage(1010, "r9"),
                                 prompt(1100, "This session ends at 11:10 (owner, word for word: \"approx\")"),
                                 usage(1110, "r10"),
                                 prompt(1200, "prog"), usage(1210, "r11"),
                                 prompt(1300, "are we still at step 13?"), usage(1310, "r12"),
                                 prompt(1400, "how is the demo and the other one going"), usage(1410, "r13")])
        self.e.state("demo-lead", "s9")
        self.e.events([{"thread": "demo", "session": "s1", "event": "start", "ts": 0}])
        self.consult("--since", "2026-01-05", "--until", "2026-01-06")
        p = self.pack("2026-01-06")
        for relay in ("PAUSE", "Steps 3 and 4", "shuts down", "messaging test", "This session ends"):
            self.assertNotIn(relay, p)
        for ask in ("prog", "are we still at step 13?", "how is the demo and the other one going"):
            self.assertIn(f"[progress] {ask}", p)
        self.assertIn("Messages the owner typed in threads (4)", p)
        self.assertIn("[complaint] are you dumb?", p)
        self.assertIn("[complaint] this result is really bad", p)
        self.assertNotIn("[complaint] Version", p)
        self.assertNotIn("[progress] check on it", p)                   # an instruction, not an ask
        self.assertNotIn("word for word", p)                            # the main chat's relays
        self.assertIn("make it blue please", p)
        self.assertIn("| repeats_per_day | 0.0 |", p)

    def test_progress_asks_about_the_other_machine_are_tagged(self):
        self.main_transcript("m1", [prompt(0, "is the peer still working?"), usage(5, "m-r1"),
                                    prompt(60, "no answer from the pc yet?"), usage(65, "m-r2"),
                                    prompt(120, "my pc is loud"), usage(125, "m-r3")])
        self.consult("--since", "2026-01-05", "--until", "2026-01-06")
        p = self.pack("2026-01-06")
        self.assertIn("[progress] is the peer still working?", p)
        self.assertIn("[progress] no answer from the pc yet?", p)
        self.assertNotIn("[progress] my pc is loud", p)

    def test_the_pack_puts_every_machine_next_to_the_meter(self):
        """consult 2026-12-15: the pack priced only this machine's dollars at a rate measured against the whole
        account's meter, 45 % a day against 9.6 meter points."""
        since = datetime(2026, 1, 5).timestamp()
        reset = T0 + 3 * 86400
        os.makedirs(os.path.join(self.e.dir, "state", "agentic"), exist_ok=True)
        with open(os.path.join(self.e.dir, "state", "agentic", "usage.log"), "w") as f:
            for t, wk in ((since - 3600, 10), (T0, 12), (T0 + 3600, 14), (T0 + 3700, 11)):   # 11: a stale session
                f.write(f"{int(t)} 1 {int(reset)} {wk} {int(reset)}\n")
        cache = os.path.join(self.e.dir, "cache", "agentic")
        os.makedirs(cache, exist_ok=True)
        with open(os.path.join(cache, "claude-usage-calibration.json"), "w") as f:
            json.dump({"v": 2, "week": 2.0, "5h": 0.5, "checked": time.time()}, f)
        os.makedirs(os.path.join(self.e.dir, ".config", "peer"))
        with open(os.path.join(self.e.dir, ".config", "peer", "collect"), "w") as f:
            f.write("# hosts\nother-box here\n")
        stub = os.path.join(self.e.dir, "no-peer")
        with open(stub, "w") as f:
            f.write("#!/bin/sh\n[ \"$1 $2\" = \"usage other-box\" ] || exit 2\n"
                    f"echo '{{\"generated\": 0, \"buckets\": {{\"{int(T0)}\": 26.0}}}}'\n")
        os.chmod(stub, 0o755)
        self.main_transcript("m1", [prompt(0, "go"), usage(5, "m-r1")])
        self.consult("--since", "2026-01-05", "--until", "2026-01-06")
        met = json.load(open(os.path.join(self.e.dir, "data", "agentic", "consult", "2026-01-06.json")))["metrics"]
        self.assertEqual(met["meter_points_per_day"], 4.0)
        self.assertAlmostEqual(met["week_percent_per_day"], met["this_machine_percent_per_day"] + 13.0, places=1)
        self.assertIn("the other machines $26 (known up to", self.pack("2026-01-06"))

    def test_around_prints_the_exchange(self):
        self.main_transcript("m1", [prompt(0, "where is the drone?"), usage(30, "m-r1", "Here it is."),
                                    prompt(5000, "much later")])
        out = self.consult("--around", datetime.fromtimestamp(T0 + 10).strftime("%Y-%m-%d %H:%M"))
        self.assertIn("where is the drone?", out)
        self.assertIn("Here it is.", out)
        self.assertNotIn("much later", out)


class SessionTest(WatchBase):
    """`thread session`: how long the laptop stays on this time, set by the main chat (owner, 2026-12-04)."""

    def setUp(self):
        super().setUp()
        self.e.state("a", "s-a", progress="1/4 working", profile="lead")
        self.e.state("b", "s-b", progress="1/4 working")
        self.file = os.path.join(self.e.dir, "state", "agentic", "session.json")

    def until(self, minutes):
        t = datetime.fromtimestamp(time.time() + minutes * 60 + 59)    # whole minutes, never earlier than asked
        return self.e.run("session", "until", t.strftime("%Y-%m-%d %H:%M"), "--note", "on until noon")

    def step(self, name="a"):
        r = subprocess.run([sys.executable, THREAD, "step", "2/4", "next"], capture_output=True, text=True,
                           env=dict(self.e.env, AGENTIC_THREAD=name))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def fits(self, minutes):
        return subprocess.run([sys.executable, THREAD, "session", "fits", str(minutes)], capture_output=True,
                              text=True, env=self.e.env)

    def test_steps_show_the_end_late_and_say_wrap_up_in_the_last_quarter_hour(self):
        self.assertEqual(self.e.run("session", "--line"), "\n")
        self.assertNotIn("Session", self.step())
        self.until(360)
        self.assertNotIn("Session", self.step())                        # 6 h left: nothing yet
        self.until(120)
        out = self.step()
        self.assertIn("Session ends at", out)
        self.assertIn("Start only runs that end 15 min before it", out)
        self.assertNotIn("Session", self.step("b"))                     # a building thread never sees the end
        self.assertEqual(self.fits(60).returncode, 0)
        r = self.fits(240)                                               # a 4-hour soak does not fit
        self.assertEqual(r.returncode, 1)
        self.assertIn("does not fit", r.stdout)
        self.until(10)
        self.assertIn("Wrap up now", self.step())
        self.assertNotIn("Session", self.step("b"))
        self.assertIn('owner: "on until noon"', self.e.run("progress", "--brief"))

    def test_watch_tells_the_main_chat_once_and_overnight_or_another_boot_means_no_end(self):
        self.until(10)
        self.e.run("watch")
        self.e.run("watch")
        lines = [l for l in (open(self.added).read().splitlines() if os.path.exists(self.added) else [])
                 if "--wake session" in l]
        self.assertEqual(len(lines), 1)
        self.assertIn("wrap up now", lines[0])
        s = json.load(open(self.file))
        s["boot"] = "another-boot"
        json.dump(s, open(self.file, "w"))
        self.assertNotIn("Session", self.step())                        # set before a reboot: forgotten
        self.e.run("session", "overnight")
        self.assertIn("stays on overnight", self.e.run("session"))
        self.assertNotIn("Session", self.step())
        self.assertIn("no session end", self.fits(600).stdout)

    def test_the_tmux_session_name_stays_main(self):
        # 2026-12-04 10:28: a SESSION constant for this file replaced the tmux session name, and every
        # `thread send` and `thread answer` said the thread wasn't running (the tmux stub here ignores -t)
        src = open(THREAD).read()
        self.assertEqual(re.findall(r"^SESSION = (.+)$", src, re.M), ['"main"'])

    def test_a_thread_cannot_set_it(self):
        r = subprocess.run([sys.executable, THREAD, "session", "until", "23:59"], capture_output=True, text=True,
                           env=dict(self.e.env, AGENTIC_ROLE="thread"))
        self.assertEqual(r.returncode, 1)
        self.assertFalse(os.path.exists(self.file))
        self.e.run("session", "until", "23:59")
        self.e.run("session", "off")
        self.assertFalse(os.path.exists(self.file))


class BudgetTest(WatchBase):
    """`thread budget`: one cap or spend target for the whole machine, set by the main chat from the owner's
    words (consult 2026-11-29, finding 2), measured against a stub usage.log and enforced by code."""

    def setUp(self):
        super().setUp()
        for n in ("a", "b"):
            self.e.state(n, "s-" + n, progress="1/4 working")
        self.usage = os.path.join(self.e.dir, "state", "agentic", "usage.log")
        os.makedirs(os.path.dirname(self.usage), exist_ok=True)
        self.file = os.path.join(self.e.dir, "state", "agentic", "budget.json")

    def meter(self, week, five=10, week_reset=400000, five_reset=9000):
        """One more status line reading: weekly and 5-hour %, resets that many seconds from now."""
        now = int(time.time())
        with open(self.usage, "a") as f:
            f.write(f"{now} {five} {now + five_reset} {week} {now + week_reset}\n")

    def step(self, name, n="2/4"):
        r = subprocess.run([sys.executable, THREAD, "step", n, "next"], capture_output=True, text=True,
                           env=dict(self.e.env, AGENTIC_THREAD=name))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def cap(self, which="week"):
        caps = [c for c in json.load(open(self.file))["caps"] if c["meter"] == which]
        self.assertLessEqual(len(caps), 1)
        return caps[0] if caps else None

    def inbox(self):
        try:
            return open(self.added).read().splitlines()
        except OSError:
            return []

    def test_a_cap_warns_each_thread_once_and_the_main_chat_once_per_crossing(self):
        self.meter(13)
        out = self.e.run("budget", "stop", "20", "--note", "set usage cap to 20% for today")
        self.assertIn("stop at 20 % of the week until midnight, now 13 % (7 points left)", out)
        b = self.cap()
        self.assertEqual(b["until"], (datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
                                      .timestamp() + 86400))              # a cap ends at midnight by default
        self.assertNotIn("Budget", self.step("a"))                         # under the cap: nothing
        self.assertEqual(self.inbox(), [])
        self.meter(21)
        warn = self.step("a")
        self.assertIn("Budget: the owner's cap is passed", warn)
        self.assertIn("now 21 % (past it by 1)", warn)
        self.assertNotIn("Budget", self.step("a", "3/4"))                  # no repeat on every step
        self.assertIn("Budget", self.step("b"))                            # each thread hears it once
        self.assertEqual(len(self.inbox()), 1)
        self.assertTrue(self.inbox()[0].startswith("add --wake needs budget cap passed: "), self.inbox())
        for used in (19, 21, 19, 22):           # sessions write old readings in between: still the same crossing
            self.meter(used)
            self.assertNotIn("Budget", self.step("a"))
            self.e.run("watch")
        self.assertEqual(len(self.inbox()), 1)
        self.meter(5, week_reset=-1)                                       # the week reset: under it again
        self.meter(5, week_reset=-1)
        self.assertNotIn("Budget", self.step("a"))
        self.meter(22)                                                     # a new crossing is news again
        self.assertIn("Budget", self.step("a"))
        self.assertEqual(len(self.inbox()), 2)

    def test_a_cap_set_below_the_meter_warns_threads_but_tells_the_main_chat_nothing_more(self):
        self.meter(13)
        self.assertIn("Already passed", self.e.run("budget", "stop", "10"))
        self.assertIn("Budget", self.step("a"))
        self.assertEqual(self.inbox(), [])

    def test_a_weekly_reset_used_early_makes_the_next_crossing_count(self):
        """2026-12-24: the week went from 99 to 0 % with the same reset time, so the cap must warn everyone again."""
        self.meter(90)
        self.e.run("budget", "stop", "95")
        self.meter(99)
        self.assertIn("Budget: the owner's cap is passed", self.step("a"))
        self.meter(0)
        self.assertNotIn("Budget", self.step("a", "3/4"))
        self.meter(96)
        self.assertIn("Budget: the owner's cap is passed", self.step("a"))
        self.assertNotIn("Budget", self.step("a", "3/4"))
        self.assertEqual(len(self.inbox()), 2)

    def test_relative_caps_5h_meter_expiry_and_off(self):
        self.meter(13, five=40)
        self.e.run("budget", "stop", "+5")
        self.assertEqual(self.cap()["percent"], 18)
        self.e.run("budget", "stop", "5h", "50", "--until", "reset")
        self.assertEqual(self.cap()["percent"], 18)                      # the weekly one stays beside it
        b = self.cap("5h")
        self.assertEqual((b["meter"], b["percent"]), ("5h", 50))
        self.assertAlmostEqual(b["until"], time.time() + 9000, delta=5)
        self.meter(13, five=55)
        self.assertIn("5-hour window", self.step("a"))
        b["until"] = time.time() - 1                   # its time is over: no budget (the one-object file of old)
        json.dump(b, open(self.file, "w"))
        self.assertEqual(self.e.run("budget", "--line"), "")
        self.assertIn("No budget set", self.e.run("budget"))
        self.assertNotIn("Budget", self.step("b"))
        self.e.run("budget", "stop", "30")
        self.e.run("budget", "off")
        self.assertFalse(os.path.exists(self.file))
        events = [json.loads(l)["event"] for l in open(os.path.join(self.e.dir, "state", "agentic", "budget.log"))]
        self.assertEqual(events, ["set", "set", "set", "off"])

    def test_only_the_main_chat_sets_it(self):
        self.meter(13)
        r = subprocess.run([sys.executable, THREAD, "budget", "stop", "20"], capture_output=True, text=True,
                           env=dict(self.e.env, AGENTIC_THREAD="a"))
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(self.file))
        for bad in (["stop"], ["stop", "0"], ["stop", "120"], ["spend", "90"], ["stop", "20", "--until", "soon"]):
            r = subprocess.run([sys.executable, THREAD, "budget", *bad], capture_output=True, text=True,
                               env=self.e.env)
            self.assertNotEqual(r.returncode, 0, bad)

    def test_a_spend_target_tells_the_main_chat_once_when_room_is_left_near_the_deadline(self):
        self.meter(40)
        self.e.run("budget", "spend", "90", "--until", "23:59")
        b = self.cap()
        b["set"], b["until"] = time.time() - 7200, time.time() + 4000      # 2 h in, over an hour to go
        json.dump(b, open(self.file, "w"))
        self.e.run("watch")
        self.assertEqual(self.inbox(), [])
        b["until"] = time.time() + 1200                                    # 20 min to go, 50 points left
        json.dump(b, open(self.file, "w"))
        self.e.run("watch")
        self.e.run("watch")
        self.assertEqual(len(self.inbox()), 1)
        self.assertIn("room left under the spend target: spend: up to 90 % of the week", self.inbox()[0])
        self.assertNotIn("Budget", self.step("a"))
        self.meter(91)                                                     # reached: it works like a cap
        self.assertIn("the spend target is passed", self.step("a"))
        self.assertIn("spend target reached", self.inbox()[-1])

    def test_a_weekly_and_a_5h_cap_hold_together_and_warn_on_their_own(self):
        self.meter(13, five=40)
        self.e.run("budget", "stop", "85", "--note", "usage cap till midnight 85%")
        out = self.e.run("budget", "stop", "90", "5h", "--until", "23:58", "--note", "90% session limit")
        self.assertIn("stop at 85 % of the week until midnight", out)
        self.assertIn("(stays)", out)
        self.assertEqual((self.cap()["percent"], self.cap("5h")["percent"]), (85, 90))
        shown = self.e.run("budget")
        self.assertIn("Budget cap: stop at 85 % of the week", shown)
        self.assertIn("Budget cap: stop at 90 % of the 5-hour window", shown)
        line = self.e.run("budget", "--line")
        self.assertIn(" | ", line)
        self.assertIn('owner: "90% session limit"', self.e.run("progress", "--brief"))
        self.assertIn('owner: "usage cap till midnight 85%"', self.e.run("progress", "--brief"))
        j = json.loads(self.e.run("budget", "--json"))
        self.assertEqual(len(j["budgets"]), 2)
        self.assertEqual(j["budget"]["until"], max(c["until"] for c in j["budgets"]))   # the one that ends last
        self.meter(50, five=91)                                             # only the 5-hour one is passed
        warn = self.step("a")
        self.assertIn("5-hour window", warn)
        self.assertNotIn("of the week until", warn)
        self.assertEqual(len(self.inbox()), 1)
        self.meter(86, five=92)                                             # now the weekly one too
        warn = self.step("a", "3/4")
        self.assertIn("85 % of the week", warn)
        self.assertNotIn("5-hour window", warn)                             # that one was told already
        self.assertEqual(len(self.inbox()), 2)
        week_id = self.cap()["id"]
        self.e.run("budget", "stop", "95", "5h")                            # the same meter: replaces that one
        self.assertEqual((self.cap()["id"], self.cap("5h")["percent"]), (week_id, 95))
        self.e.run("budget", "off", "5h")
        self.assertIsNone(self.cap("5h"))
        self.assertEqual(self.cap()["id"], week_id)
        self.assertNotEqual(subprocess.run([sys.executable, THREAD, "budget", "off", "day"], capture_output=True,
                                           env=self.e.env).returncode, 0)
        self.e.run("budget", "off")
        self.assertFalse(os.path.exists(self.file))

    def test_progress_and_its_brief_form_show_it(self):
        self.meter(13)
        self.assertEqual(self.e.run("progress", "--brief"), "\n")         # no budget, no thread: as before
        self.e.run("budget", "stop", "20")
        self.assertIn("Budget cap: stop at 20 % of the week", self.e.run("progress", "--brief"))
        self.assertIn("Budget cap: stop at 20 % of the week", self.e.run("progress"))
        self.assertTrue(self.e.run("budget", "--line").startswith("cap: stop at 20 %"))

    def test_a_paused_thread_with_all_steps_done_goes_on_when_a_message_waits(self):
        """2026-12-26: two threads at N/N were paused, one with a message that came during the pause, one with work
        parked until the reset; the watch continued neither."""
        names = ["asked", "nothing", "before", "again", "parked"]
        self.threads([(n, "6/6 done", "idle") for n in names])
        for i in range(len(names)):
            with open(os.path.join(self.e.dir, f"screen-{i}"), "w") as f:
                f.write("done\n❯ \n")
        tmux, sent = os.path.join(self.bin, "tmux"), os.path.join(self.e.dir, "sent")
        body = open(tmux).read().replace("#!/bin/sh\n", f'#!/bin/sh\n[ "$1" = send-keys ] && echo "$*" >> {sent}\n'
                                         'for last; do :; done\n', 1).replace('"${4#%}"', '"${last#%}"')
        open(tmux, "w").write(body)
        end = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d 23:00")
        self.meter(13, five=50)
        self.e.run("budget", "stop", "60", "5h", "--until", end, "--resume")
        self.meter(13, five=61)
        for n in names:
            out = self.step(n, "6/6")
            self.assertIn("continues you only if a message reached you during the pause", out)
            self.assertIn("thread step 6/7", out)
        self.step("parked", "6/7")                                         # as the pause told it to
        told = os.path.join(self.e.dir, "state", "agentic", "budget-told.json")
        t = json.load(open(told))                                          # paused an hour ago, reset 10 min ago
        now = time.time()
        t["since"] = {n: now - 3600 for n in names}
        for c in t["caps"].values():
            c["paused"] = {n: now - 600 for n in c["paused"]}
        json.dump(t, open(told, "w"))
        self.meter(13, five=3, five_reset=18000)
        ago = lambda m: now - m * 60 - T0
        peer = lambda m: dict(prompt(ago(m), "please also do this"), isMeta=True, origin={"kind": "peer"})
        self.e.transcript("s-asked", [prompt(ago(90)), answer(ago(55)), peer(40), answer(ago(39))])
        self.e.transcript("s-nothing", [prompt(ago(90)), answer(ago(55))])
        self.e.transcript("s-before", [prompt(ago(90)), peer(70), answer(ago(55))])
        self.e.transcript("s-again", [prompt(ago(90)), answer(ago(55)), peer(40), answer(ago(39)), peer(8),
                                      answer(ago(6))])                     # a message after the reset woke it already
        self.e.run("watch")
        lines = [l for l in open(sent) if "budget pause is over" in l]
        self.assertEqual(sorted(l.split()[2] for l in lines), ["%0", "%4"])
        self.assertIn("a message reached you during the pause", [l for l in lines if "%0" in l][0])
        self.assertIn("go on with the next step", [l for l in lines if "%4" in l][0])

    def test_a_resume_cap_pauses_threads_and_the_watch_continues_them_after_the_reset(self):
        """`--resume`: past the cap each thread pauses at its next step; after the meter's reset the watch types
        one message into each paused thread, nobody else, and only while the cap holds and no other cap is passed."""
        self.threads([("a", "1/4 working", "idle"), ("b", "1/4 working", "idle"), ("c", "1/4 working", "idle")])
        for i in range(3):
            with open(os.path.join(self.e.dir, f"screen-{i}"), "w") as f:
                f.write("done\n❯ \n")
        tmux = os.path.join(self.bin, "tmux")
        sent = os.path.join(self.e.dir, "sent")
        body = open(tmux).read().replace("#!/bin/sh\n", f'#!/bin/sh\n[ "$1" = send-keys ] && echo "$*" >> {sent}\n'
                                         'for last; do :; done\n', 1).replace('"${4#%}"', '"${last#%}"')  # also -e
        open(tmux, "w").write(body)
        told = os.path.join(self.e.dir, "state", "agentic", "budget-told.json")

        def typed():
            try:
                return [l.split()[2] for l in open(sent) if "budget pause is over" in l]
            except OSError:
                return []

        def reset_passed():                       # the reset each pause saw is over now
            t = json.load(open(told))
            for c in t["caps"].values():
                c["paused"] = {n: time.time() - 1 for n in c.get("paused", {})}
            json.dump(t, open(told, "w"))

        end = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d 23:00")
        for bad in (["--until", "reset"], ["--until", end, "spend"]):
            args = ["budget", "spend" if "spend" in bad else "stop", "60", "5h", "--resume"] + bad[:2]
            r = subprocess.run([sys.executable, THREAD, *args], capture_output=True, text=True, env=self.e.env)
            self.assertNotEqual(r.returncode, 0, args)
        self.meter(13, five=50)
        out = self.e.run("budget", "stop", "60", "5h", "--until", end, "--resume", "--note", "pause at 60, go on at 0")
        self.assertIn("pause at 60 % of the 5-hour window and resume at its reset", out)
        self.assertTrue(self.cap("5h")["resume"])
        self.assertNotIn("Budget", self.step("a"))
        self.meter(13, five=61)
        self.assertIn("Budget pause: the owner's cap is passed", self.step("a"))
        self.assertIn("continues you with one message after the reset", self.step("b"))
        self.assertNotIn("Budget", self.step("a", "3/4"))
        self.assertEqual(len(self.inbox()), 1)
        self.assertIn("leave them paused until then", self.inbox()[0])
        self.e.run("watch")
        self.assertEqual(typed(), [])                                      # its reset is still ahead
        self.meter(13, five=59)                                            # a small step back is no reset
        self.e.run("watch")
        self.assertEqual(typed(), [])
        self.meter(13, five=61)
        reset_passed()
        self.meter(13, five=3, five_reset=18000)                           # the new window, first points in
        self.e.run("watch")
        self.assertEqual(sorted(typed()), ["%0", "%1"])                    # a and b, never c
        self.assertIn("continued a, b with one message each", self.inbox()[-1])
        self.e.run("watch")
        self.assertEqual(len(typed()), 2)                                  # once only
        self.meter(13, five=65)                                            # a second crossing: again
        self.assertIn("Budget pause", self.step("a"))
        reset_passed()
        self.meter(13, five=1, five_reset=18000)
        self.e.run("watch")
        self.assertEqual(typed()[2:], ["%0"])
        self.meter(13, five=65)                                            # a reset used before the window's end:
        self.assertIn("Budget pause", self.step("a"))                      # goes on at once, and the cap holds again
        told_lines = len(self.inbox())
        self.meter(13, five=0)
        self.e.run("watch")
        self.assertEqual(typed()[3:], ["%0"])
        open(sent, "w").close()
        self.meter(13, five=62)
        self.assertIn("Budget pause", self.step("a"))
        self.assertEqual(len(self.inbox()), told_lines + 2)                # continued, cap passed
        self.meter(13, five=1)
        self.e.run("watch")
        with open(sent, "a") as f:                                         # three as before
            f.write("send-keys -t %0 budget pause is over\n" * 2)
        self.assertEqual(len(typed()), 3)
        self.e.run("budget", "stop", "20")                                 # another cap passed holds it
        self.meter(25, five=70)
        self.assertIn("Budget pause", self.step("a"))
        reset_passed()
        self.meter(25, five=2)
        self.e.run("watch")
        self.assertEqual(len(typed()), 3)
        self.e.run("budget", "off", "week")
        self.e.run("watch")
        self.assertEqual(typed()[3:], ["%0"])
        self.meter(13, five=80)                                            # a cap whose time is over before the
        self.assertIn("Budget pause", self.step("b"))                      # reset: whom it paused goes on then
        b = self.cap("5h")
        b["until"] = time.time() - 1
        json.dump({"caps": [b]}, open(self.file, "w"))
        self.e.run("watch")
        self.assertEqual([l.split()[2] for l in open(sent) if "raised, lifted or has ended" in l], ["%1"])
        self.assertIn("continued b with one message each", self.inbox()[-1])
        self.e.run("watch")
        self.assertEqual(len([l for l in open(sent) if "raised, lifted or has ended" in l]), 1)
        self.assertEqual(len(typed()), 4)

    def place(self, name, folder, vs=""):
        """Put a thread into a folder (the stub's are all in /tmp)."""
        f = os.path.join(self.e.threads, name + ".md")
        text = open(f).read().replace("folder: /tmp", f"folder: {folder}" + (f"\norigin: bare\nvs: {vs}" if vs else ""))
        open(f, "w").write(text)

    def scoped(self):
        """A repo with a worktree outside it; a works in the repo, b in the worktree, c elsewhere, d bare on it."""
        repo, tree = os.path.join(self.e.dir, "demo"), os.path.join(self.e.dir, "elsewhere", "tree")
        os.makedirs(os.path.join(repo, "sub"))
        git = lambda *a: subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.com", *a],
                                        capture_output=True, check=True)
        git("init", "-q")
        git("commit", "-q", "--allow-empty", "-m", "x")
        git("worktree", "add", "-q", tree)
        os.makedirs(repo + "-other")
        for n in ("c", "d"):
            self.e.state(n, "s-" + n, progress="1/4 working")
        self.place("a", os.path.join(repo, "sub"))
        self.place("b", tree)
        self.place("c", repo + "-other")                                    # the same start of the name is not inside
        self.place("d", "/tmp", vs=repo)
        return repo

    def fails(self, *args):
        r = subprocess.run([sys.executable, THREAD, "budget", *args], capture_output=True, text=True, env=self.e.env)
        self.assertNotEqual(r.returncode, 0, args)
        return r.stderr

    def test_a_cap_only_for_a_folder_leaves_every_other_thread_alone(self):
        repo = self.scoped()
        self.meter(13, five=40)
        self.e.run("budget", "stop", "75")
        self.e.run("budget", "stop", "50", "5h", "--resume", "--until", "23:58", "--note", "only this one")
        out = self.e.run("budget", "stop", "50", "5h", "--resume", "--until", "23:58", "--note", "only this one",
                         "--only", repo)
        self.assertIn("now: a, b. All other threads go on", out)
        self.e.run("budget", "off", "5h", "--only", "all")                  # the one for everyone goes, the other stays
        self.assertEqual((self.cap()["percent"], self.cap("5h")["only"], self.cap("5h")["note"]),
                         (75, [os.path.realpath(repo)], "only this one"))
        self.assertIn("limits now: a, b\n", self.e.run("budget"))
        self.assertIn("cap only for ~/demo: pause at 50 %", self.e.run("progress", "--brief"))
        self.assertNotIn("Budget", self.step("a"))
        self.meter(13, five=51)
        self.assertNotIn("Budget", self.step("c"))
        self.assertIn("Budget pause", self.step("a"))
        self.assertIn("Budget pause", self.step("b"))                       # a worktree of the repo, elsewhere
        self.assertNotIn("Budget", self.step("c", "3/4"))
        news = [l for l in self.inbox() if " budget " in l]                 # (d's window is closed: the watch says so)
        self.assertEqual(len(news), 1, news)
        self.assertIn("cap passed only for ~/demo, all other threads go on", news[0])
        told = json.load(open(os.path.join(self.e.dir, "state", "agentic", "budget-told.json")))
        self.assertEqual(sorted(told["caps"][self.cap("5h")["id"]]["paused"]), ["a", "b"])
        j = json.loads(self.e.run("budget", "--json"))
        self.assertEqual([b.get("stopped") for b in j["budgets"]], [None, ["a", "b"]])
        self.assertEqual(j["budget"]["meter"], "week")                      # night's default end: a cap for everyone
        line = lambda who: self.e.run("budget", "--line", "--for", who)
        self.assertNotIn("5-hour", line("c"))
        self.assertIn("of the week", line("c"))
        for who in ("a", "d", repo, "c," + repo):                           # d: a review run of it
            self.assertIn("5-hour", line(who), who)
        self.meter(76, five=51)                                             # the one for everyone still reaches all
        for n in ("a", "c"):
            self.assertIn("of the week", self.step(n, "3/4"))

    def test_caps_for_different_threads_stand_side_by_side_and_the_lowest_decides(self):
        repo = self.scoped()
        self.meter(13, five=20)
        for args in (["70"], ["50", "--only", repo], ["30", "--only", "a"], ["40", "--only", "c"]):
            self.e.run("budget", "stop", args[0], "5h", *args[1:], "--resume", "--until", "23:58")
        caps = lambda: sorted(c["percent"] for c in json.load(open(self.file))["caps"])
        self.assertEqual(caps(), [30, 40, 50, 70])
        self.e.run("budget", "stop", "45", "5h", "--only", "c", "--until", "23:58")
        self.assertEqual(caps(), [30, 45, 50, 70])                          # the same scope: replaced
        self.meter(13, five=55)
        warn = self.step("a")
        self.assertEqual(warn.count("Budget"), 1)                           # under two passed ones: one, the lowest
        self.assertIn("pause at 30 %", warn)
        self.assertIn("pause at 50 %", self.step("b"))
        self.assertIn("stop at 45 %", self.step("c"))
        self.assertIn("No such budget", self.fails("off", "5h", "--only", "b"))
        self.e.run("budget", "off", "5h", "--only", "c")
        self.assertEqual(caps(), [30, 50, 70])
        self.e.run("budget", "stop", "80", "--only", "a,c", "--until", "23:58")
        self.e.run("budget", "off", "--only", "c,a")                        # any order
        self.assertEqual(caps(), [30, 50, 70])
        for bad in (["stop", "50", "--only", "nobody"], ["stop", "50", "--only", repo + "/no"], ["stop", "50", "--only", ""],
                    ["spend", "90", "--until", "23:58", "--only", "a"], ["off", "--only"]):
            self.fails(*bad)
        self.assertEqual(caps(), [30, 50, 70])

    def test_lifting_or_raising_a_cap_continues_whom_it_paused_unless_another_one_holds_them(self):
        self.threads([("a", "1/4 working", "idle"), ("b", "1/4 working", "idle")])
        for i in range(2):
            with open(os.path.join(self.e.dir, f"screen-{i}"), "w") as f:
                f.write("done\n❯ \n")
        tmux, sent = os.path.join(self.bin, "tmux"), os.path.join(self.e.dir, "sent")
        body = open(tmux).read().replace("#!/bin/sh\n", f'#!/bin/sh\n[ "$1" = send-keys ] && echo "$*" >> {sent}\n'
                                         'for last; do :; done\n', 1).replace('"${4#%}"', '"${last#%}"')
        open(tmux, "w").write(body)

        def typed():
            self.e.run("watch")
            try:
                return [l.split()[2] for l in open(sent) if "raised, lifted or has ended" in l]
            except OSError:
                return []
        self.meter(13, five=55)
        for n in ("a", "b"):
            self.e.run("budget", "stop", "50", "5h", "--only", n, "--resume", "--until", "23:58")
            self.assertIn("Budget pause", self.step(n))
        self.assertEqual(typed(), [])
        self.assertIn("continued at the next `thread watch` unless another cap holds them: a",
                      self.e.run("budget", "stop", "52", "5h", "--only", "a", "--resume", "--until", "23:58"))
        self.assertEqual(typed(), [])                                       # raised, and still passed
        self.e.run("budget", "stop", "90", "5h", "--only", "a", "--resume", "--until", "23:58")
        self.assertEqual(typed(), ["%0"])
        self.e.run("budget", "stop", "10", "--only", "b", "--until", "23:58")
        self.e.run("budget", "off", "5h", "--only", "b")
        self.assertEqual(typed(), ["%0"])                                   # the weekly one holds b
        self.e.run("budget", "off")
        self.assertEqual(typed(), ["%0", "%1"])
        self.assertEqual(typed(), ["%0", "%1"])                             # once


def turn_end(sec, uid, ms=60000):
    return {"type": "system", "subtype": "turn_duration", "durationMs": ms, "timestamp": iso(sec), "uuid": uid}


def tool(sec, tid, name, **inp):
    return {"type": "assistant", "timestamp": iso(sec),
            "message": {"content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}}


class BudgetPauseTest(unittest.TestCase):
    """The pauses of a --resume cap and the session's wrap-up line, with thread as a module, `thread resume` and the
    inbox replaced."""

    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="thread-test-")
        self.old = dict(os.environ)
        for k in [k for k in os.environ if k.startswith(("XDG_", "AGENTIC_", "TMUX"))]:
            del os.environ[k]
        os.environ.update(HOME=self.d, XDG_DATA_HOME=self.d + "/data", XDG_STATE_HOME=self.d + "/state",
                          XDG_CACHE_HOME=self.d + "/cache", XDG_CONFIG_HOME=self.d + "/config")
        l = importlib.machinery.SourceFileLoader("thread_mod", THREAD)
        self.t = importlib.util.module_from_spec(importlib.util.spec_from_loader("thread_mod", l))
        l.exec_module(self.t)
        assert self.t.STATE_DIR.startswith(self.d), self.t.STATE_DIR
        os.makedirs(self.t.STATE_DIR, exist_ok=True)
        self.sent, self.told = [], []
        self.t.budget_tell = lambda text, level="needs": self.told.append(text) or True
        self.t.live_state = lambda *a: "paused"
        self.real_read = self.t.read
        self.t.read = lambda n: ({"status": "running", "progress": "1/4 x"}, "")
        self.t.steps = lambda fm: (1, 4)
        self.now = datetime(2026, 1, 5, 22, 0).timestamp()

    def tearDown(self):
        os.environ.clear(); os.environ.update(self.old); shutil.rmtree(self.d)

    def reading(self, at, five, five_at, week=10):
        with open(self.t.USAGE_LOG, "a") as f:
            f.write(f"{at} {five} {five_at} {week} {self.now + 500000}\n")

    def cap(self, until, **kw):
        self.t.write_caps([dict({"id": "c1", "kind": "stop", "meter": "5h", "percent": 80, "resume": True,
                                 "set": self.now - 60, "until": until}, **kw)])

    def run_resume(self, at, fake=None):
        real = self.t.subprocess.run
        def run(cmd, **kw):
            self.sent.append(cmd[3])
            if fake:
                return fake(cmd, **kw)
            return subprocess.CompletedProcess(cmd, 0, "", "")
        self.t.subprocess.run = run
        try:
            return self.t.budget_resume({}, {}, at)
        finally:
            self.t.subprocess.run = real

    def pause(self, *names):
        for n in names:
            self.assertIn("Budget pause", self.t.budget_check(n, self.now) or "")

    def test_the_bars_file_is_never_seen_half_written(self):
        os.makedirs(self.t.PROGRESS, exist_ok=True)
        for i in range(40):
            with open(os.path.join(self.t.PROGRESS, f"t{i}.json"), "w") as f:
                json.dump({"name": f"t{i}", "state": "idle", "detail": "x" * 400, "at": i}, f)
        self.t.rebuild_progress()
        out, seen, dump = self.d + "/cache/agentic-threads.json", [], self.t.json.dump

        def slow(obj, f, **kw):                  # the bar reads while it is being written
            f.flush()
            with open(out) as r:
                seen.append(r.read())
            return dump(obj, f, **kw)
        self.t.json.dump = slow
        try:
            self.t.rebuild_progress()
        finally:
            self.t.json.dump = dump
        self.assertEqual([len(json.loads(x or "[]")) for x in seen], [40])

    def test_a_state_file_moved_away_during_a_write_is_written_whole(self):
        self.t.write("demo", {"name": "demo", "status": "running", "session": "s"}, "## Goal\nx\n")
        real = self.real_read
        fm, body = real("demo")
        fm["status"] = "stopped"
        self.t.read = lambda n: (None, "")                  # `thread bare` moved it between the two looks
        self.t.write("demo", fm, body)
        self.assertEqual(real("demo")[0]["status"], "stopped")

    def test_a_hanging_resume_does_not_lose_the_other_pauses(self):
        reset = self.now + 3600
        self.reading(self.now, 85, reset)
        self.cap(self.now + 86400)
        self.pause("a", "b", "c")
        def hang_on_a(cmd, **kw):
            if cmd[3] == "a":
                raise subprocess.TimeoutExpired(cmd, 120)   # `thread resume a` takes over 120 s
            return subprocess.CompletedProcess(cmd, 0, "", "")
        self.run_resume(reset + 60, hang_on_a)
        self.run_resume(reset + 360)          # next watch tick, all is well again
        self.assertEqual(self.sent, ["a", "b", "c"], "the pauses of b and c are gone for good")
        self.assertTrue([x for x in self.told if "`thread resume` of a" in x], self.told)

    def test_a_pause_goes_on_when_its_cap_ends_before_the_reset(self):
        self.reading(self.now, 85, self.now + 4 * 3600)
        self.cap(self.now + 3600)                           # 23:00, the reset only at 02:00
        warn = self.t.budget_check("a", self.now)
        self.assertIn("once the cap ends at 23:00", warn)
        self.assertNotIn("reset", warn)
        self.assertIn("once the cap ends at 23:00; leave them paused until then", self.told[0])
        self.run_resume(self.now + 3500)
        self.assertEqual(self.sent, [])                     # the cap still holds
        self.run_resume(self.now + 3700)
        self.run_resume(self.now + 4000)
        self.assertEqual(self.sent, ["a"])                  # once, long before the reset

    def test_a_thread_still_wrapping_up_when_its_cap_ends_goes_on_at_a_later_watch(self):
        self.reading(self.now, 85, self.now + 4 * 3600)
        self.cap(self.now + 3600)
        self.pause("a", "b")
        asked = {"b"}                                       # b got a prompt since: it works again by itself
        self.t.asked_in_pause = lambda fm, since, reset=0: fm["name"] in asked
        self.t.read = lambda n: ({"name": n, "status": "running", "progress": "1/4 x"}, "")
        self.t.live_state = lambda *a: "working"
        self.run_resume(self.now + 3700)
        self.assertEqual(self.sent, [])
        self.t.live_state = lambda *a: "paused"
        self.run_resume(self.now + 4000)
        self.run_resume(self.now + 4300)
        self.assertEqual(self.sent, ["a"])

    def test_a_cap_file_that_cant_be_read_continues_nobody(self):
        self.reading(self.now, 85, self.now + 4 * 3600)
        self.cap(self.now + 3600)
        self.pause("a")
        with open(self.t.BUDGET) as f:
            good = f.read()
        with open(self.t.BUDGET, "w") as f:
            f.write("{")
        self.run_resume(self.now + 60)
        self.assertEqual(self.sent, [])
        with open(self.t.BUDGET, "w") as f:
            f.write(good)
        self.run_resume(self.now + 3700)
        self.assertEqual(self.sent, ["a"])

    def test_a_step_of_another_thread_under_a_new_cap_keeps_the_pauses_of_the_ended_one(self):
        self.reading(self.now, 85, self.now + 4 * 3600)
        self.cap(self.now + 3600)
        self.pause("a")
        later = self.now + 3700
        self.cap(later + 86400, id="c2", percent=95)        # a new one, set after the first one's end
        self.t.budget_check("b", later)                     # rewrites the record of the pauses
        self.run_resume(later + 60)
        self.assertEqual(self.sent, ["a"])

    def test_a_new_cap_that_is_passed_holds_the_pauses_of_the_ended_one(self):
        reset = self.now + 4 * 3600
        self.reading(self.now, 85, reset)
        self.cap(self.now + 3600)
        self.pause("a")
        later = self.now + 3700
        self.cap(later + 86400, id="c2")
        self.t.budget_check("a", later)     # paused by both now
        self.run_resume(later + 60)
        self.assertEqual(self.sent, [])
        self.run_resume(reset + 60)
        self.run_resume(reset + 360)
        self.assertEqual(self.sent, ["a"], "one message, not one per cap")

    def test_a_wrap_up_line_the_inbox_did_not_take_is_not_marked_told(self):
        s = {"boot": self.t.boot_id(), "until": self.now + 600, "note": ""}
        json.dump(s, open(self.t.SESSION_FILE, "w"))
        real = self.t.subprocess.run
        self.t.subprocess.run = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "disk full")
        try:
            self.t.session_check(self.now)
        finally:
            self.t.subprocess.run = real
        self.assertNotIn("told", json.load(open(self.t.SESSION_FILE)), "marked told, though nothing was told")


    @unittest.skipUnless(shutil.which("tmux"), "no tmux")
    def test_only_the_active_pane_of_the_window_in_front_is_where_the_owner_works(self):
        # With a real tmux on a socket of its own: a stub can't tell whether tmux understands the format.
        tm = ["tmux", "-S", self.d + "/sock", "-f", "/dev/null"]
        env = dict(os.environ, TERM="xterm")
        run = lambda *a: subprocess.run(tm + list(a), capture_output=True, text=True, env=env, check=True).stdout
        run("new-session", "-d", "-s", "x", "-x", "100", "-y", "40", "sleep 60")
        foot = os.path.join(self.d, "foot")                 # the terminal: a shell named foot with the client in it
        shutil.copy(shutil.which("bash"), foot)
        master, slave = os.openpty()
        p = subprocess.Popen([foot, "-c", shlex.join(tm + ["attach", "-t", "x"]) + "; :"], stdin=slave, stdout=slave,
                             stderr=slave, env=env, start_new_session=True)
        try:
            end = time.time() + 10
            while not run("list-clients") and time.time() < end:
                time.sleep(0.05)
            self.t.sh = lambda cmd, *a, **kw: json.dumps({"pid": p.pid}) if cmd[0] == "hyprctl" else run(*cmd[1:])
            one = run("list-panes", "-t", "x", "-F", "#{pane_id}").strip()
            self.assertTrue(self.t.pane_focused(one), "the only pane of the window in front")
            run("split-window", "-t", "x", "sleep 60")
            two = run("display", "-p", "-t", "x", "#{pane_id}").strip()
            self.assertNotEqual(one, two)
            self.assertTrue(self.t.pane_focused(two), "the active pane")
            self.assertFalse(self.t.pane_focused(one), "the pane beside it")
        finally:
            subprocess.run(tm + ["kill-server"], capture_output=True)
            p.kill()
            p.wait()
            os.close(master)
            os.close(slave)


class BareTest(WatchBase):
    """`thread bare`: a plain session as a baseline, followed only from outside (no hooks load in it)."""

    def setUp(self):
        super().setUp()
        self.work = os.path.join(self.e.dir, "work")
        self.folder = os.path.join(self.work, "demo-simple")
        self.vs = os.path.join(self.work, "demo")
        os.makedirs(self.vs)
        with open(os.path.join(self.e.dir, "settings.json"), "w") as f:
            json.dump({"permissions": {"deny": ["Read(~/.ssh/id_*)"], "defaultMode": "auto"},
                       "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command",
                                                                                "command": "~/hooks/ci-budget.sh"}]},
                                                {"matcher": "AskUserQuestion", "hooks": [{"type": "command",
                                                                                          "command": "other.sh"}]}],
                                 "Stop": [{"hooks": [{"type": "command", "command": "track.sh"}]}]}}, f)
        os.makedirs(os.path.join(self.e.dir, ".claude"), exist_ok=True)
        shutil.move(os.path.join(self.e.dir, "settings.json"), os.path.join(self.e.dir, ".claude", "settings.json"))

    def bare(self, *args):
        return subprocess.run([sys.executable, THREAD, "bare", *args], capture_output=True, text=True, env=self.e.env)

    def record(self, name="demo-simple", sid="s-bare"):
        with open(os.path.join(self.e.threads, name + ".md"), "w") as f:
            f.write(f"---\nname: {name}\nfolder: {self.folder}\nmodel: haiku\nstatus: running\norigin: bare\n"
                    f"vs: {self.vs}\nsession: {sid}\nstarted: 2026-01-05 11:00\n---\n\n## Goal\ndemo\n")

    def live(self, screen, state="idle", name="demo-simple"):
        with open(self.wins, "w") as f:
            f.write(f"{name}\t2\t100\t%0\t0\n" if screen is not None else "")
        with open(self.agents, "w") as f:
            json.dump([{"sessionId": "s-bare", "status": state, "state": state, "cwd": self.folder}]
                      if screen is not None else [], f)
        with open(os.path.join(self.e.dir, "screen-0"), "w") as f:
            f.write("\n".join(screen or []) + "\n")

    def lines(self):
        try:
            return [l.strip() for l in open(self.added)]
        except OSError:
            return []

    def progress(self):
        return json.load(open(os.path.join(self.e.dir, "state", "agentic", "progress", "demo-simple.json")))

    def test_a_verdict_asks_a_clean_clone_one_question_and_wait_collects_the_answer(self):
        git = lambda *a: subprocess.run(["git", "-C", self.vs, *a], capture_output=True, check=True)
        git("init", "-q")
        with open(os.path.join(self.vs, "README.md"), "w") as f:
            f.write("demo")
        git("add", "README.md")
        git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "FEAT: demo")
        open(os.path.join(self.vs, "draft.md"), "w").close()                # not committed: no visitor sees it
        r = subprocess.run([sys.executable, THREAD, "verdict", "demo-verdict", self.vs, "haiku"], capture_output=True,
                           text=True, env=self.e.env)
        self.assertNotEqual(r.returncode, 0)                                 # no --reader
        r = subprocess.run([sys.executable, THREAD, "verdict", "demo-verdict", self.vs, "haiku", "--reader",
                            "a developer who might use it"], capture_output=True, text=True, env=self.e.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        fm = open(os.path.join(self.e.threads, "demo-verdict.md")).read()
        folder = re.search(r"^folder: (.+)$", fm, re.M).group(1)
        self.assertEqual(sorted(os.listdir(folder)), [".git", "README.md"])
        self.assertEqual(subprocess.run(["git", "-C", folder, "remote"], capture_output=True, text=True).stdout, "")
        run = os.path.join(self.e.threads, ".run")
        argv = shlex.split(open(os.path.join(run, "demo-verdict.sh")).read().splitlines()[-1])
        self.assertEqual(argv[-1], "please rate this project 1-10 as a developer who might use it. what holds it "
                                   "back, and what would move it up?")
        guard = json.load(open(argv[argv.index("--settings") + 1]))
        deny = guard["permissions"]["deny"]
        self.assertIn("Read(~/.ssh/id_*)", deny)
        self.assertIn("Read(~" + self.vs[len(self.e.dir):] + "/**)", deny)    # not the repo itself
        sid = re.search(r"^session: (.+)$", fm, re.M).group(1)
        self.e.transcript(sid, [prompt(0, argv[-1]), answer(60, "7/10.\n\nWhat holds it back: the English."),
                                {"type": "system", "subtype": "turn_duration", "durationMs": 60000, "uuid": "u1",
                                 "timestamp": iso(61)}])
        out = os.path.join(self.e.dir, "verdict.md")
        r = subprocess.run([sys.executable, THREAD, "verdict", "demo-verdict", "--wait", "--out", out],
                           capture_output=True, text=True, env=dict(self.e.env, THREAD_VERDICT_POLL="0.1"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("What holds it back: the English.", r.stdout)
        self.assertIn("What holds it back: the English.", open(out).read())

    def test_a_verdict_still_working_after_a_failed_tool_call_is_not_given_up(self):
        # 2026-12-10: `--wait` said "its turn stopped without finishing" twice while the verdict still worked,
        # its last entry an `npx tsc` that exited 1.
        self.record("demo-verdict")
        with open(os.path.join(self.e.threads, "demo-verdict.md")) as f:
            fm = f.read().replace("origin: bare\n", "origin: bare\nverdict: a developer\n")
        with open(os.path.join(self.e.threads, "demo-verdict.md"), "w") as f:
            f.write(fm)
        failed = {"type": "user", "uuid": "u-res", "timestamp": iso(20), "message": {"content": [
            {"type": "tool_result", "tool_use_id": "t1", "is_error": True, "content": "Exit code 1\nerror TS2304"}]}}
        self.e.transcript("s-bare", [prompt(0, "please rate this project"),
                                     dict(tool(10, "t1", "Bash", command="npx tsc"), uuid="u-tool"), failed])
        wait = lambda: subprocess.run([sys.executable, THREAD, "verdict", "demo-verdict", "--wait"],
                                      capture_output=True, text=True,
                                      env=dict(self.e.env, THREAD_VERDICT_POLL="0.1", THREAD_VERDICT_WAIT="0.5"))
        self.live(["⏺ Bash(npx tsc)", "  ⎿  Exit code 1", "✻ Thinking… (esc to interrupt)"], state="busy",
                  name="demo-verdict")
        r = wait()
        self.assertEqual(r.returncode, 1)
        self.assertIn("it still works", r.stderr)
        self.assertNotIn("stopped", r.stderr)
        self.live(["⏺ Bash(npx tsc)", "  ⎿  Exit code 1", "❯ "], state="idle", name="demo-verdict")
        r = wait()                                                  # at its prompt with no answer: cut
        self.assertIn("its turn stopped without finishing", r.stderr)
        self.live(None, name="demo-verdict")
        self.assertIn("its session is gone", wait().stderr)

    def test_a_folder_with_files_is_refused_and_stays_as_it_was(self):
        os.makedirs(self.folder)
        with open(os.path.join(self.folder, "keep.txt"), "w") as f:
            f.write("x")
        r = self.bare("demo-simple", self.folder, "haiku", "--vs", self.vs, "--", "Build a demo.")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not empty", r.stderr)
        self.assertEqual(os.listdir(self.folder), ["keep.txt"])
        self.assertFalse(os.path.exists(os.path.join(self.e.threads, "demo-simple.md")))
        for bad in (["--vs", self.work], ["--vs", os.path.join(self.e.dir, "nowhere")], []):
            r = self.bare("demo-x", os.path.join(self.work, "x"), "haiku", *bad, "--", "hi")
            self.assertNotEqual(r.returncode, 0, bad)
        r = self.bare("demo-x", os.path.join(self.work, "x"), "haiku", "--vs", self.vs)     # no prompt
        self.assertNotEqual(r.returncode, 0)

    def test_start_writes_nothing_into_the_folder_and_passes_the_prompt_as_given(self):
        with open(os.path.join(self.e.dir, ".claude", "CLAUDE.md"), "w") as f:      # the owner's global rules
            f.write("rules")
        with open(os.path.join(self.work, "CLAUDE.md"), "w") as f:
            f.write("more rules")
        r = self.bare("demo-simple", self.folder, "haiku", "--effort", "low", "--vs", self.vs, "--",
                      "Build a small key-value store.", "Keep it simple.")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(os.listdir(self.folder), [".git"])
        run = os.path.join(self.e.threads, ".run")
        script = open(os.path.join(run, "demo-simple.sh")).read()
        argv = shlex.split(script.splitlines()[-1])
        self.assertEqual(argv[-1], "Build a small key-value store. Keep it simple.")
        for flag in ("--setting-sources", "--strict-mcp-config", "--disable-slash-commands", "--session-id"):
            self.assertIn(flag, argv)
        self.assertEqual(argv[argv.index("--setting-sources") + 1], "project")
        self.assertNotIn("-n", argv)
        self.assertNotIn("--append-system-prompt", argv)
        self.assertIn("AGENTIC_ROLE=bare", argv)
        guard = json.load(open(argv[argv.index("--settings") + 1]))
        self.assertTrue(guard["permissions"]["deny"])                       # the secret denies come along
        self.assertEqual([h["hooks"][0]["command"] for h in guard["hooks"]["PreToolUse"]], ["~/hooks/ci-budget.sh"])
        self.assertEqual(set(guard), {"permissions", "hooks", "claudeMdExcludes"})   # nothing else
        self.assertEqual(sorted(guard["claudeMdExcludes"]),
                         sorted([os.path.join(self.e.dir, ".claude", "CLAUDE.md"), os.path.join(self.work, "CLAUDE.md")]))
        self.assertNotIn(self.vs, json.dumps(guard))
        fm = open(os.path.join(self.e.threads, "demo-simple.md")).read()
        self.assertIn("origin: bare", fm)
        self.assertIn(f"vs: {self.vs}", fm)

    def test_followed_from_outside_one_line_per_ended_turn(self):
        self.record()
        os.makedirs(os.path.join(self.e.dir, "state", "agentic", "progress"))
        with open(os.path.join(self.e.dir, "state", "agentic", "progress", "demo-simple.json"), "w") as f:
            json.dump({"name": "demo-simple", "state": "working", "since": int(time.time()), "signal": "bare"}, f)
        foot = ("─" * 40, "❯ ", "─" * 40, "  ⏵⏵ auto mode on")
        entries = [prompt(0, "Build a demo."), bash(5, "t1", "ls"), result(6, "t1", "x")]
        self.e.transcript("s-bare", entries)
        self.live(["✶ Thinking… (2m)", *foot[:3], "  ⏵⏵ auto mode on · esc to interrupt"], "busy")
        self.e.run("list")
        self.assertEqual((self.progress()["state"], self.lines()), ("working", []))
        # its turn ends, and a popup (a tip, a survey) comes up after it: still one "turn ended" line
        entries += [answer(60, "Built it.\nDetails follow."), turn_end(61, "u1", 120000)]
        self.e.transcript("s-bare", entries)
        self.live(["● Built it.", "Teach auto mode?", "❯ 1. Yes", "  2. Not now",
                   "Enter to confirm · Esc to cancel"])
        for _ in range(3):
            self.e.run("list")
        self.assertEqual(self.progress()["state"], "idle")
        self.assertEqual(len(self.lines()), 1)
        self.assertIn("turn ended after 2 min", self.lines()[0])
        self.assertIn("Built it.", self.lines()[0])
        self.assertTrue(self.lines()[0].startswith("add --wake idle thread"))
        # a whole turn between two polls still gives its line
        entries += [prompt(100, "Add tests."), answer(150, "Added."), turn_end(151, "u2")]
        self.e.transcript("s-bare", entries)
        self.live(["● Added.", *foot])
        self.e.run("progress")
        self.assertEqual(len(self.lines()), 2)
        # a dialog in the middle of a turn
        entries += [prompt(200, "Push it."), bash(205, "t2", "git push")]
        self.e.transcript("s-bare", entries)
        self.live(["Allow this command?", "❯ 1. Yes", "  2. No", "Enter to select · Esc to cancel"], "busy")
        self.e.run("list")
        self.e.run("list")
        self.assertEqual(self.progress()["state"], "needs you")
        self.assertEqual(len(self.lines()), 3)
        self.assertIn("add --wake needs thread", self.lines()[2])
        # the session closes: stopped, one line, no progress file left
        self.live(None)
        self.e.run("list")
        self.e.run("list")
        self.assertEqual(len(self.lines()), 4)
        self.assertIn("session closed", self.lines()[3])
        self.assertIn("status: stopped", open(os.path.join(self.e.threads, "demo-simple.md")).read())
        self.assertFalse(os.path.exists(os.path.join(self.e.dir, "state", "agentic", "progress", "demo-simple.json")))

    def test_a_turn_cut_by_an_error_or_esc_still_ends_once(self):
        # Esc and API or usage-limit errors write no turn_duration entry (45 of 45 in real transcripts, 2026-12-03)
        self.record()
        os.makedirs(os.path.join(self.e.dir, "state", "agentic", "progress"))
        with open(os.path.join(self.e.dir, "state", "agentic", "progress", "demo-simple.json"), "w") as f:
            json.dump({"name": "demo-simple", "state": "working", "since": int(time.time()), "signal": "bare"}, f)
        err = dict(answer(30, "API Error: usage limit reached"), isApiErrorMessage=True, uuid="e1")
        entries = [dict(prompt(0, "Build a demo."), uuid="p1"), dict(bash(5, "t1", "ls"), uuid="b1"), err]
        self.e.transcript("s-bare", entries)
        foot = ("─" * 40, "❯ ", "─" * 40, "  ⏵⏵ auto mode on")
        self.live(["● API Error: usage limit reached", *foot])
        for _ in range(3):
            self.e.run("list")
        self.assertEqual(self.progress()["state"], "idle")
        self.assertEqual(len(self.lines()), 1)
        self.assertIn("stopped on an error: API Error: usage limit reached", self.lines()[0])
        entries += [dict(prompt(60, "Go on."), uuid="p2"),
                    dict(prompt(70, "[Request interrupted by user]"), uuid="i1")]
        self.e.transcript("s-bare", entries)
        self.live(["  ⎿  Interrupted · What should Claude do instead?", *foot])
        self.e.run("list")
        self.e.run("list")
        self.assertEqual(len(self.lines()), 2)
        self.assertIn("was interrupted", self.lines()[1])
        r = subprocess.run([sys.executable, THREAD, "send", "demo-simple", "go on"], capture_output=True, text=True,
                           env=self.e.env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("bare run", r.stderr)

    def test_audit_lists_paths_outside_and_marks_the_compared_project(self):
        self.record()
        os.makedirs(self.folder)
        tp = self.e.transcript("s-bare", [
            prompt(0, "Build a demo."),
            tool(1, "a", "Write", file_path=os.path.join(self.folder, "main.py"), content="x"),
            tool(2, "b", "Read", file_path="notes.md"),
            bash(3, "c", "ls ../demo/src && cat /etc/hostname > /dev/null"),
            tool(4, "d", "Grep", pattern="fn main", path=os.path.join(self.e.dir, "work", "demo-old")),
        ])
        sub = os.path.join(tp[:-6], "subagents")
        os.makedirs(sub)
        with open(os.path.join(sub, "agent-1.jsonl"), "w") as f:
            f.write(json.dumps(tool(5, "e", "Read", file_path=os.path.join(self.vs, "PLAN.md"))) + "\n")
        r = subprocess.run([sys.executable, THREAD, "bare-audit", "demo-simple", "--json"], capture_output=True,
                           text=True, env=self.e.env)
        self.assertEqual(r.returncode, 1, r.stderr)
        rows = json.loads(r.stdout)["outside"]
        got = sorted((os.path.relpath(x["path"], self.work) if x["path"].startswith(self.work) else x["path"],
                      x["vs"], x["tool"]) for x in rows)
        self.assertEqual(got, [("/etc/hostname", False, "Bash"), ("demo-old", True, "Grep"), ("demo/PLAN.md", True, "subagent Read"),
                               ("demo/src", True, "Bash")])
        text = subprocess.run([sys.executable, THREAD, "bare-audit", "demo-simple"], capture_output=True, text=True,
                              env=self.e.env).stdout
        self.assertIn("!!", text)
        self.assertNotIn("main.py", text)
        self.assertNotIn("notes.md", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
