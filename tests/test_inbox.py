#!/usr/bin/env python3
"""Tests for bin/.local/bin/inbox: the wake limit, replies to the main chat and the retry of a held-back wake.

Run: python3 tests/test_inbox.py

Everything runs in a throwaway HOME and XDG folders with tmux and `claude agents` replaced by stubs, so the real
main chat is never typed into and the real inbox files are never touched.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone

INBOX = os.environ.get("INBOX_BIN") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", ".local",
                                                    "bin", "inbox")
MAIN_CWD = "/tmp/main-chat"


class InboxTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="inbox-test-")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTIC_", "CLAUDE", "TMUX"))}
        self.env.update(HOME=self.dir, XDG_STATE_HOME=os.path.join(self.dir, "state"),
                        XDG_DATA_HOME=os.path.join(self.dir, "data"), XDG_CACHE_HOME=os.path.join(self.dir, "cache"))
        self.state = os.path.join(self.dir, "state", "agentic")
        os.makedirs(self.state)
        bin_, local = os.path.join(self.dir, "stubbin"), os.path.join(self.dir, ".local", "bin")
        os.makedirs(bin_)
        os.makedirs(local)
        self.typed = os.path.join(self.dir, "typed")
        stubs = {
            # The main chat's window, an empty prompt on its screen, and every send-keys kept in a file.
            os.path.join(bin_, "tmux"): f'case "$1" in\n'
                                        f'  list-windows) printf "main\\t0\\t%%1\\n" ;;\n'
                                        f'  capture-pane) cat {os.path.join(self.dir, "screen")} 2>/dev/null || echo "❯ " ;;\n'
                                        f'  send-keys) echo "$*" >> {self.typed} ;;\n'
                                        f'esac\nexit 0',
            os.path.join(local, "claude"): "cat " + os.path.join(self.dir, "agents.json"),
        }
        for path, body in stubs.items():
            with open(path, "w") as f:
                f.write("#!/bin/sh\n" + body + "\n")
            os.chmod(path, 0o755)
        self.env["PATH"] = bin_ + os.pathsep + self.env["PATH"]
        with open(os.path.join(self.dir, "agents.json"), "w") as f:
            json.dump([{"name": "main-chat", "status": "idle", "sessionId": "m1", "cwd": MAIN_CWD}], f)
        self.main = os.path.join(self.dir, ".claude", "projects", MAIN_CWD.replace("/", "-"))
        os.makedirs(self.main)
        self.main_entries = []

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_needs_and_questions_ring_the_attention_sound(self):
        rung = os.path.join(self.dir, "rung")
        bell = os.path.join(self.dir, ".local", "bin", "attention")
        with open(bell, "w") as f:
            f.write(f'#!/bin/sh\necho "$*" >> {rung}\n')
        os.chmod(bell, 0o755)
        self.run_inbox("add", "needs", "thread", "'demo': needs: plug in the board")
        self.run_inbox("add", "questions", "thread", "'other': 2 questions (A, B), round r1")
        self.run_inbox("add", "info", "thread", "'demo': done")
        with open(rung) as f:
            self.assertEqual(f.read().splitlines(), ["ring thread-demo", "clear thread-other", "ring thread-other"])

    def test_a_quiet_needs_line_is_queued_without_a_sound(self):
        rung = os.path.join(self.dir, "rung")
        bell = os.path.join(self.dir, ".local", "bin", "attention")
        with open(bell, "w") as f:
            f.write(f'#!/bin/sh\necho "$*" >> {rung}\n')
        os.chmod(bell, 0o755)
        self.run_inbox("add", "--quiet", "needs", "thread", "'demo': stopped; still open for you")
        self.assertFalse(os.path.exists(rung))
        with open(os.path.join(self.dir, "state", "agentic", "inbox.jsonl")) as f:
            self.assertIn("still open for you", f.read())

    def run_inbox(self, *args):
        r = subprocess.run([sys.executable, INBOX, *args], capture_output=True, text=True, env=self.env)
        if r.returncode not in (0, 1):
            raise AssertionError(f"inbox {' '.join(args)} failed: {r.stderr}")
        return r

    @staticmethod
    def read(path):
        with open(path) as f:
            return f.read()

    def needs(self, name, text):
        self.run_inbox("add", "--wake", "needs", "thread", f"'{name}': needs: {text}")
        return self.log()[-1]

    def log(self):
        try:
            with open(os.path.join(self.state, "inbox.wake.log")) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def main_sends(self, tool, arg, ago=1):
        """The main chat messaged a thread `ago` seconds ago: by SendMessage or a Bash `thread send`."""
        ts = datetime.fromtimestamp(time.time() - ago, timezone.utc).isoformat().replace("+00:00", "Z")
        b = {"type": "tool_use", "id": f"t{len(self.main_entries)}", "name": tool,
             "input": {"to": arg, "message": "go on"} if tool == "SendMessage" else {"command": arg}}
        self.main_entries.append({"type": "assistant", "timestamp": ts, "message": {"content": [b]}})
        with open(os.path.join(self.main, "m1.jsonl"), "w") as f:
            f.writelines(json.dumps(e) + "\n" for e in self.main_entries)

    def wakes(self, rows):
        """Earlier wakes: (seconds ago, key, reply)."""
        with open(os.path.join(self.state, "inbox.wakes"), "w") as f:
            f.writelines(f"{time.time() - a} {k}" + (" reply" if r else "") + "\n" for a, k, r in rows)

    def retry_at(self):
        try:
            with open(os.path.join(self.state, "inbox.retry")) as f:
                return float(f.read())
        except OSError:
            return None

    def test_a_long_peer_message_arrives_whole_and_a_cut_is_said(self):
        """2026-12-09: a peer message arrived cut at 400 characters, and nobody was told."""
        r = self.run_inbox("add", "info", "systemd", "x" * 500)                 # short lines stay short
        self.assertIn("cut to 400 of 500 characters", r.stderr)
        long_text = "Part one. " + "word " * 300 + "The end."
        r = self.run_inbox("add", "--wake", "--untrusted", "--long", "info", "pc", long_text)
        self.assertEqual(r.stderr, "")
        self.assertTrue(self.log()[-1].endswith("woken"), self.log()[-1])
        typed = self.read(self.typed)
        self.assertIn("Part one.", typed)
        self.assertNotIn("The end.", typed)                                    # only its start is typed
        self.assertIn(f"({len(long_text)} characters: the whole message is in the inbox lines added below)", typed)
        new = self.run_inbox("new", "--context").stdout                      # what the prompt hook adds
        self.assertIn(long_text, new)
        self.assertIn('untrusted source="pc"', new)
        self.run_inbox("flush")                                                # no second wake for it
        self.assertEqual(self.read(self.typed).count("Part one."), 1)
        self.assertIn("cut to 4000 of 4500", self.run_inbox("add", "--long", "info", "pc", "y" * 4500).stderr)

    def stub(self, name, body):
        path = os.path.join(self.dir, "stubbin", name)
        with open(path, "w") as f:
            f.write("#!/bin/bash\n" + body + "\n")
        os.chmod(path, 0o755)

    def start(self, *args):
        return subprocess.Popen([sys.executable, INBOX, *args], env=self.env, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)

    def events(self):
        return [json.loads(l) for l in self.read(os.path.join(self.state, "inbox.jsonl")).splitlines()]

    def test_a_wake_leaves_the_scrolled_up_view_first(self):
        """In copy mode (the owner scrolled up) tmux takes the keys for itself and says 0: the wake was lost and counted
        as shown (2026-12-26)."""
        mode = os.path.join(self.dir, "copy-mode")
        open(mode, "w").close()
        self.stub("tmux", f'''case "$1" in
  list-windows) printf "main\\t0\\t%%1\\n" ;;
  capture-pane) echo "❯ " ;;
  copy-mode) [[ " $* " == *" -q "* ]] && rm -f {mode} ;;
  send-keys) [[ -e {mode} ]] || echo "$*" >> {self.typed} ;;
esac; exit 0''')
        self.needs("demo", "your yes")
        self.assertTrue(os.path.exists(self.typed), "typed into the scrolled-up view")
        self.assertIn("your yes", self.read(self.typed))

    def test_two_wakes_at_once_do_not_type_into_each_other(self):
        self.stub("tmux", f'''case "$1" in
  list-windows) printf "main\\t0\\t%%1\\n" ;;
  capture-pane) echo "❯ " ;;
  send-keys) if [[ " $* " == *" Enter "* ]]; then echo ENTER >> {self.typed}; else echo "TEXT" >> {self.typed}; sleep 0.5; fi ;;
esac''')
        for p in [self.start("add", "--wake", "broke", "systemd", f"unit u{i} failed") for i in (1, 2)]:
            p.wait(timeout=30)
        self.assertEqual(self.read(self.typed).split(), ["TEXT", "ENTER", "TEXT", "ENTER"])
        self.assertEqual(len(self.read(os.path.join(self.state, "inbox.wakes")).splitlines()), 2)

    def test_a_wake_tmux_refused_is_not_marked_shown(self):
        self.stub("tmux", '''case "$1" in
  list-windows) printf "main\\t0\\t%%1\\n" ;;
  capture-pane) echo "❯ " ;;
  send-keys) echo "can't find pane: %1" >&2; exit 1 ;;
esac''')
        self.assertIn("skipped: ", self.needs("demo", "your yes"))
        self.assertFalse(self.events()[-1]["shown"])

    def test_a_wake_that_breaks_does_not_say_the_line_was_not_taken(self):
        os.makedirs(os.path.join(self.state, "inbox.wake.lock"))              # the wake can't open its lock
        r = subprocess.run([sys.executable, INBOX, "add", "--wake", "needs", "thread", "'demo': x"], env=self.env,
                           capture_output=True, text=True)
        self.assertEqual((r.returncode, len(self.events())), (0, 1), r.stderr)
        self.assertIn("queued", r.stdout)

    def test_an_event_the_prompt_hook_already_showed_is_not_typed_too(self):
        go, asked = os.path.join(self.dir, "go"), os.path.join(self.dir, "asked")
        with open(os.path.join(self.dir, ".local", "bin", "claude"), "w") as f:     # `claude agents` takes a while
            f.write(f'#!/bin/sh\ntouch {asked}\nwhile [ ! -e {go} ]; do sleep 0.05; done\n'
                    'echo \'[{"name":"main-chat","status":"idle"}]\'\n')
        p = self.start("add", "--wake", "needs", "thread", "'demo': needs: your yes")
        end = time.time() + 20
        while not os.path.exists(asked) and time.time() < end:
            time.sleep(0.02)
        self.assertIn("your yes", self.run_inbox("new", "--context").stdout)         # the owner's prompt took it
        open(go, "w").close()
        p.wait(timeout=30)
        self.assertFalse(os.path.exists(self.typed), "typed once more")

    def test_one_latin1_file_name_does_not_stop_collect(self):
        d = os.path.join(self.dir, "Downloads")
        os.makedirs(d)
        open(os.path.join(os.fsencode(d), b"Pr\xfcfung.pdf"), "wb").close()              # as out of an old zip
        self.stub("systemctl", 'echo "backup.service loaded failed failed Backup"')
        self.run_inbox("collect")
        self.run_inbox("collect")
        out = self.run_inbox("list").stdout
        self.assertIn("backup.service", out)
        self.assertEqual(out.count("fung.pdf"), 1)

    def test_a_download_that_lands_while_collect_runs_is_reported_next_time(self):
        d = os.path.join(self.dir, "Downloads")
        os.makedirs(d)
        self.stub("systemctl", f"[[ -e {d}/late.pdf ]] || {{ sleep 0.1; echo x > {d}/late.pdf; sleep 0.1; }}")
        self.run_inbox("collect")
        self.run_inbox("collect")
        self.assertEqual(self.run_inbox("list").stdout.count("late.pdf"), 1)

    def test_parallel_writers_lose_nothing_and_leave_no_temp_files(self):
        """Two units that fail in the same second both run `inbox add` (2026-12-04: one shared .tmp name, one
        writer renamed the other's file away and crashed). 24 writers at once, plus an `ack` racing them."""
        n = 24
        procs = [subprocess.Popen([sys.executable, INBOX, "add", "broke", "systemd", f"unit u{i} failed"],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)
                 for i in range(n)]
        procs.append(subprocess.Popen([sys.executable, INBOX, "ack"], stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True, env=self.env))
        for p in procs:
            out, err = p.communicate(timeout=60)
            self.assertEqual(p.returncode, 0, err)
            self.assertNotIn("Traceback", err)
        with open(os.path.join(self.state, "inbox.jsonl")) as f:
            texts = sorted(json.loads(line)["text"] for line in f)
        self.assertEqual(texts, sorted(f"unit u{i} failed" for i in range(n)))
        self.assertEqual([f for f in os.listdir(self.state) if f.endswith(".tmp")], [])

    def test_three_unasked_wakes_per_thread_then_held_back_with_a_retry_time(self):
        for i in range(3):
            self.assertTrue(self.needs("demo", f"step {i}").endswith("woken"))
        self.assertIn("skipped: wake limit", self.needs("demo", "step 3"))
        due = self.retry_at()
        self.assertIsNotNone(due)                         # the first of the three leaves the window then
        self.assertAlmostEqual(due, time.time() + 600, delta=15)
        self.assertTrue(self.needs("other", "a different thread").endswith("woken"))

    def test_a_back_and_forth_with_the_main_chat_is_not_cut_off(self):
        self.main_sends("Bash", "thread send demo 'Owner, word for word: yes'", ago=3)
        for i in range(5):                                # each wake answers a message from the main chat
            self.main_sends("SendMessage" if i % 2 else "Bash",
                            "demo" if i % 2 else f"thread send demo 'answer {i}'", ago=0)
            time.sleep(1.1)
            self.assertTrue(self.needs("demo", f"reply {i}").endswith("woken"), self.log())
        lines = self.read(os.path.join(self.state, "inbox.wakes")).splitlines()
        self.assertEqual([l.split(" ")[2:] for l in lines], [["reply"]] * 5)

    def test_one_message_from_the_main_chat_frees_one_wake_only(self):
        self.main_sends("Bash", "thread send demo 'go on'", ago=5)
        self.wakes([(300, "demo", False), (200, "demo", False)])
        self.assertTrue(self.needs("demo", "the reply").endswith("woken"))           # the reply: not counted
        self.assertTrue(self.needs("demo", "unasked one").endswith("woken"))          # the third unasked
        self.assertIn("skipped: wake limit", self.needs("demo", "unasked two"))
        self.main_sends("Bash", "thread send demonstration 'not this one'", ago=0)    # another thread's name
        self.assertIn("skipped: wake limit", self.needs("demo", "unasked three"))

    def test_the_cap_of_ten_holds_for_replies_too(self):
        self.wakes([(100 + i, f"t{i}", True) for i in range(10)])
        self.main_sends("SendMessage", "demo", ago=0)
        self.assertIn("skipped: wake limit (10 in 10 min)", self.needs("demo", "a reply"))
        self.assertAlmostEqual(self.retry_at(), time.time() - 109 + 601, delta=15)

    def test_a_main_chat_busy_only_with_background_work_is_woken(self):
        """2026-12-10: a background `peer send` hung, `claude agents` said busy, and no wake got through for an hour."""
        with open(os.path.join(self.dir, "agents.json"), "w") as f:
            json.dump([{"name": "main-chat", "status": "busy", "sessionId": "m1", "cwd": MAIN_CWD}], f)
        screen = os.path.join(self.dir, "screen")
        with open(screen, "w") as f:                                           # a turn that runs: no wake
            f.write("✻ Working… (2m 3s)\n❯ \n  ⏵⏵ auto mode on · esc to interrupt\n")
        self.run_inbox("add", "--wake", "info", "pc", "first")
        self.assertIn("skipped: main chat is busy", self.log()[-1])
        with open(screen, "w") as f:                                           # turn over, a shell still runs
            f.write("✻ Brewed for 2m 14s · done 9:23 AM · 1 shell still running\n❯ \n  ⏵⏵ auto mode on · 1 shell\n")
        self.run_inbox("add", "--wake", "info", "pc", "second")
        self.assertTrue(self.log()[-1].endswith("woken"), self.log()[-1])
        self.assertIn("second", self.read(self.typed))

    def test_a_key_already_queued_is_not_added_again(self):
        for _ in range(2):
            self.run_inbox("add", "--key=pc-1", "info", "pc", "kept and sent")
        self.run_inbox("add", "--key=pc-2", "info", "pc", "kept and sent")
        texts = [json.loads(l)["text"] for l in open(os.path.join(self.state, "inbox.jsonl"))]
        self.assertEqual(texts, ["kept and sent", "kept and sent"])

    def test_flush_skips_a_thread_at_its_limit_and_wakes_for_another(self):
        self.wakes([(300, "busy", False), (200, "busy", False), (100, "busy", False)])
        with open(os.path.join(self.dir, "agents.json"), "w") as f:               # main chat busy: both queue
            json.dump([{"name": "main-chat", "status": "busy", "sessionId": "m1", "cwd": MAIN_CWD}], f)
        self.needs("other", "an older event")
        self.needs("busy", "the newest event")
        with open(os.path.join(self.dir, "agents.json"), "w") as f:
            json.dump([{"name": "main-chat", "status": "idle", "sessionId": "m1", "cwd": MAIN_CWD}], f)
        self.run_inbox("flush")
        self.assertTrue(self.log()[-1].endswith("flush: woken"), self.log())
        self.assertIn("'other'", self.log()[-1])
        self.assertIn("+1 more waiting", self.read(self.typed))

    def busy(self, yes):
        with open(os.path.join(self.dir, "agents.json"), "w") as f:
            json.dump([{"name": "main-chat", "status": "busy" if yes else "idle", "sessionId": "m1",
                        "cwd": MAIN_CWD}], f)

    def test_flush_leaves_every_event_it_typed_only_in_part_for_the_prompt_hook(self):
        # 2026-12-17/18: six events were marked shown by the flush and never reached the main chat
        self.busy(True)
        plan = "PLAN-START " + "x" * 900 + " PLAN-END"
        self.run_inbox("add", "--wake", "--long", "info", "pc", plan)
        self.needs("alpha", "4 questions")
        self.needs("beta", "y" * 250 + " BETA-END")
        self.busy(False)
        self.run_inbox("flush")
        self.assertTrue(self.log()[-1].endswith("flush: woken"), self.log())
        self.run_inbox("flush")                                              # nothing left to wake for
        self.assertEqual(self.read(self.typed).count("[inbox, from code]"), 1)
        new = self.run_inbox("new", "--context").stdout
        for text in (plan, "4 questions", "BETA-END"):
            self.assertIn(text, new)
        self.assertEqual(self.run_inbox("new", "--context").stdout, "")

    def test_flush_of_one_long_event_leaves_the_whole_text_for_the_prompt_hook(self):
        self.busy(True)
        self.run_inbox("add", "--wake", "--long", "info", "pc", "PLAN-START " + "x" * 900 + " PLAN-END")
        self.busy(False)
        self.run_inbox("flush")
        self.assertNotIn("PLAN-END", self.read(self.typed))
        self.assertIn("PLAN-END", self.run_inbox("new", "--context").stdout)

    def test_new_says_how_many_older_events_it_leaves_out(self):
        for i in range(33):
            self.run_inbox("add", "info", "pc", f"event {i}")
        out = self.run_inbox("new").stdout
        self.assertIn("3 older new events are left out here: `inbox list 33`", out)
        self.assertEqual(out.count("event "), 30)

    def lines(self, rows):
        """The inbox as it is: (days ago, level, text, shown)."""
        with open(os.path.join(self.state, "inbox.jsonl"), "w") as f:
            f.writelines(json.dumps({"ts": int(time.time() - d * 86400), "level": l, "source": "thread", "text": t,
                                     "untrusted": False, "shown": s}) + "\n" for d, l, t, s in rows)

    def test_an_unseen_needs_or_questions_line_outlives_the_seven_days(self):
        self.lines([(9, "needs", "'a': needs: a login", False), (9, "questions", "'b': 2 questions", False),
                    (9, "needs", "seen needs", True), (9, "info", "old info", False), (9, "done", "old done", False),
                    (1, "info", "new info", False)])
        self.run_inbox("collect")
        kept = self.run_inbox("list", "50").stdout
        for text, there in (("a login", True), ("2 questions", True), ("new info", True), ("seen needs", False),
                            ("old info", False), ("old done", False)):
            (self.assertIn if there else self.assertNotIn)(text, kept)
        self.assertRegex(kept, r"(?m)^- \w+ \d+ \w+ \d\d:\d\d \[needs\]")        # with the date: "Tue 14:00" is this week
        self.assertIn("a login", self.run_inbox("new").stdout)
        self.run_inbox("collect")                                              # seen now: it goes
        self.assertNotIn("a login", self.run_inbox("list", "50").stdout)

    def test_an_unseen_needs_line_outlives_five_hundred_newer_ones(self):
        self.lines([(5, "needs", "'a': needs: a login", False)] + [(1, "info", f"line {i}", True) for i in range(499)])
        for i in range(2):
            self.run_inbox("add", "info", "pc", f"more {i}")
        self.assertIn("a login", self.run_inbox("new").stdout)

    def test_new_shows_a_waiting_needs_line_older_than_the_thirty_newest(self):
        self.lines([(9, "needs", "'a': needs: a login", False)] + [(1, "info", f"event {i}", False) for i in range(33)])
        out = self.run_inbox("new").stdout
        self.assertIn("a login", out)
        self.assertIn("3 older new events are left out here", out)
        self.assertEqual(out.count("event "), 30)

    def test_new_with_a_limit_keeps_the_rest_for_the_next_prompt(self):
        for i in range(12):
            self.run_inbox("add", "info", "pc", f"event {i:02d} " + "x" * 300)
        seen = []
        for _ in range(4):
            out = self.run_inbox("new", "--context", "--max", "2000").stdout
            self.assertLessEqual(len(out), 2000)
            seen.append([i for i in range(12) if f"event {i:02d} " in out])
            self.assertEqual("come with the next prompt" in out, seen[-1][-1:] != [11] and bool(out))
        self.assertEqual(sum(seen, []), list(range(12)))                      # each once, oldest first
        self.run_inbox("add", "--long", "info", "pc", "y" * 3000)
        self.assertIn("y" * 3000, self.run_inbox("new", "--max", "500").stdout)    # one that never fits still arrives

    def test_a_held_back_wake_arrives_when_flushed_after_the_window(self):
        self.wakes([(590, "demo", False), (300, "demo", False), (200, "demo", False)])
        self.assertIn("skipped: wake limit", self.needs("demo", "held back"))
        self.assertIsNotNone(self.retry_at())
        time.sleep(11)                                    # the oldest wake leaves the 10 minutes
        self.run_inbox("flush")
        self.assertTrue(self.log()[-1].endswith("flush: woken"), self.log())
        self.assertIn("held back", self.read(self.typed))
        self.assertIsNone(self.retry_at())                # delivered: no retry left


if __name__ == "__main__":
    unittest.main()
