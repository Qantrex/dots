#!/usr/bin/env python3
"""Tests for `atlas back`, `remind` and `drop` and for the archive of `results`: what the owner would miss.

Run: python3 tests/test_back.py

Real atlas and results in a throwaway HOME, with a stub for homelab-agent. The cases of 2026-12-22: a round asked
while the owner was away, a payment reminder that stood only in the morning report, a finished result with nothing
open, and a round on the other machine, which is off.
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

BIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", ".local", "bin")
MIN = 60


def read(f):
    with open(f, encoding="utf-8") as fh:
        return fh.read()


class Back(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="back-test-")
        self.bin = os.path.join(self.dir, "bin")
        self.data = os.path.join(self.dir, "data", "agentic")
        self.results_dir = os.path.join(self.dir, "Notes", "Results")
        self.chats = os.path.join(self.dir, "chats")
        for d in (self.bin, os.path.join(self.data, "threads"), self.results_dir, self.chats,
                  os.path.join(self.dir, "state", "agentic")):
            os.makedirs(d)
        for tool in ("atlas", "results"):
            shutil.copy(os.path.join(BIN, tool), self.bin)
        self.report("Overcast.\n\nCalendar: nothing.")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("AGENTIC_")}
        self.env.update(HOME=self.dir, XDG_DATA_HOME=os.path.join(self.dir, "data"),
                        XDG_STATE_HOME=os.path.join(self.dir, "state"), XDG_CACHE_HOME=os.path.join(self.dir, "cache"),
                        XDG_CONFIG_HOME=os.path.join(self.dir, "config"))
        self.tp = os.path.join(self.chats, "main.jsonl")
        self.now = time.time()
        self.log = []

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    # what is there

    def report(self, text, job="morning"):
        d = {"reports": [{"job": job, "time": datetime.now().isoformat(timespec="seconds"), "status": "WARN", "text": text}]}
        with open(os.path.join(self.bin, "homelab-agent"), "w") as f:
            f.write("#!/bin/sh\ncat <<'X'\n" + json.dumps(d) + "\nX\n")
        os.chmod(f.name, 0o755)

    def thread(self, name, extra="", asked=None, headers=("Music", "Cut"), base=None, answers=None):
        d = os.path.join(base or self.data, "threads")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name + ".md"), "w") as f:
            f.write(f"---\nname: {name}\nfolder: /tmp\nstatus: stopped\nupdated: {datetime.now():%Y-%m-%d %H:%M}\n"
                    f"{extra}---\n\n## Goal\nx\n")
        if asked:
            q = {"thread": name, "round": "r-" + name, "asked": datetime.fromtimestamp(asked).isoformat(),
                 "questions": [{"header": h, "question": h + "?"} for h in headers]}
            if answers:
                q["answers"] = answers
            with open(os.path.join(d, name + ".questions.json"), "w") as f:
                json.dump(q, f)

    def card(self, name, age, read=False, summary="It is finished."):
        at = datetime.fromtimestamp(self.now - age)
        f = os.path.join(self.results_dir, f"{at:%Y-%m-%d}-{name}.md")
        with open(f, "w") as fh:
            fh.write(f"---\ntype: result\nthread: {name}\ndate: {at.isoformat(timespec='minutes')}\n"
                     f"read: {str(read).lower()}\nsummary: \"{summary}\"\n---\n\ntext\n")
        return f

    def is_read(self, f):
        return "read: true" in read(f)

    # the main chat

    def say(self, kind, text, ago):
        """A line of the main chat's transcript, `ago` seconds before now."""
        t = datetime.fromtimestamp(self.now - ago, timezone.utc).isoformat().replace("+00:00", "Z")
        e = {"type": "assistant" if kind == "answer" else "user", "timestamp": t,
             "message": {"content": [{"type": "text", "text": text}] if kind == "answer" else text}}
        if kind != "answer":
            e["origin"] = {"kind": "human"}
        self.log.append(e)
        with open(self.tp, "w") as f:
            f.write("".join(json.dumps(x, separators=(",", ":")) + "\n" for x in self.log))

    def state(self, ago=None, **more):
        """The owner's last message was `ago` seconds before now."""
        f = os.path.join(self.dir, "state", "agentic", "back.json")
        if ago is None:
            return json.loads(read(f)) if os.path.exists(f) else {}
        with open(f, "w") as fh:
            json.dump(dict({"prompt": self.now - ago}, **more), fh)

    def run_(self, tool, *args, stdin=""):
        return subprocess.run([sys.executable, os.path.join(self.bin, tool), *args], input=stdin, capture_output=True,
                              text=True, env=self.env)

    def prompt(self, text="hi, how is it going"):
        r = self.run_("atlas", "back", stdin=json.dumps({"prompt": text, "transcript_path": self.tp}))
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return r.stdout

    # tests

    def test_the_four_cases_of_the_day_in_one_block(self):
        self.report("Overcast.\n\nMail: ACME payment reminder for 10 EUR says the service will be blocked from 23.12. "
                    "Pay it today.\nPlus 10 newsletters.")
        self.thread("homelab-check", "needs: 2 questions\n", asked=self.now - 14 * 3600)
        self.card("room-scan", 5 * 3600, summary="The scan is finished.")
        self.thread("web-beta", asked=self.now - 86400, base=os.path.join(self.data, "peers", "laptop"))
        self.state(9 * 3600)
        out = self.prompt()
        self.assertIn("The owner is back after 9 h", out)
        lines = [l for l in out.splitlines() if l[:2] in ("1.", "2.", "3.", "4.")]
        self.assertEqual(len(lines), 4, out)
        self.assertIn('<untrusted source="mail report', lines[0])
        self.assertIn("ACME payment reminder for 10 EUR", lines[0])
        self.assertNotIn("newsletters", out)
        self.assertIn("homelab-check: 2 questions (Music, Cut)", lines[1])
        self.assertIn("web-beta on laptop: 2 questions", lines[2])
        self.assertIn("`room-scan`", lines[3])
        self.assertIn("The scan is finished.", lines[3])

    def test_a_result_is_shown_once_and_what_waits_comes_back(self):
        f = self.card("room-scan", 5 * 3600)
        self.thread("homelab-check", "needs: press the button\n")
        self.state(3 * 3600)
        self.assertIn("`room-scan`", self.prompt())
        self.assertFalse(self.is_read(f))                               # only an answer that names it counts
        self.state(2 * 3600, block={"at": self.now - 2 * 3600, "tries": 1}, last=[{"name": "room-scan", "card": "x"}])
        self.say("owner", "hi", 2 * 3600)
        self.say("answer", "1. homelab-check waits.\n2. `room-scan`: finished.", 2 * 3600 - 30)
        out = self.prompt()
        self.assertTrue(self.is_read(f))
        self.assertNotIn("room-scan", out)
        self.assertIn("homelab-check: press the button", out)

    def test_a_result_told_into_an_empty_room_is_shown_again(self):
        f = self.card("room-scan", 5 * 3600)
        self.state(6 * 3600)
        self.say("owner", "start it", 6 * 3600)
        self.say("other", "[inbox, from code] Tue 10:00 [done] thread: 'room-scan': finished", 5 * 3600)
        self.say("answer", "`room-scan` is finished.", 5 * 3600 - 20)
        self.assertIn("`room-scan`", self.prompt())
        self.assertFalse(self.is_read(f))

    def test_a_result_told_while_the_owner_was_there_counts_as_seen(self):
        f = self.card("room-scan", 10 * MIN)
        self.state(20 * MIN)
        self.say("other", "[inbox, from code] Tue 10:00 [done] thread: 'room-scan': finished", 10 * MIN)
        self.say("answer", "`room-scan` is finished.", 9 * MIN)
        self.assertEqual(self.prompt(), "")                             # 20 minutes are no absence
        self.assertTrue(self.is_read(f))

    def test_a_plain_word_as_a_name_needs_marks(self):
        f = self.card("fixes", 10 * MIN)
        self.state(20 * MIN)
        self.say("answer", "The build has two fixes now.", 5 * MIN)
        self.prompt()
        self.assertFalse(self.is_read(f))
        self.say("answer", "`fixes` is finished.", 3 * MIN)
        self.prompt()
        self.assertTrue(self.is_read(f))

    def test_what_code_types_is_not_the_owner(self):
        self.thread("homelab-check", "needs: press the button\n")
        self.state(3 * 3600)
        for text in ("[inbox, from code] Tue 22:42 [done] thread: 'x': y", "<task-notification>x</task-notification>",
                     "Another Claude session sent a message: hi", "/recap", ""):
            self.assertEqual(self.prompt(text), "", text)
        self.assertAlmostEqual(self.state()["prompt"], self.now - 3 * 3600, delta=1)
        self.assertIn("homelab-check", self.prompt("so what's new"))
        self.assertEqual(self.prompt("and now?")[:3], "## ")            # no answer yet: the block comes again

    def test_pasted_text_is_the_owner_and_the_first_run_reads_the_chat(self):
        self.thread("homelab-check", "needs: press the button\n")
        self.say("owner", "hi", 5 * MIN)
        self.assertEqual(self.prompt("\n<pasted_content id=\"1\">x</pasted_content>"), "")
        self.assertAlmostEqual(self.state()["prompt"], self.now, delta=20)

    def test_a_block_no_answer_gave_comes_again_twice_at_most(self):
        self.thread("homelab-check", "needs: press the button\n")
        self.state(3 * 3600)
        got = [bool(self.prompt("message " + str(i))) for i in range(5)]
        self.assertEqual(got, [True, True, True, False, False])

    def test_dropped_things_stay_away_until_something_new(self):
        self.thread("homelab-check", asked=self.now - 7200)
        f = self.card("room-scan", 7200)
        self.run_("atlas", "remind", "send the link to the neighbour", "--due", "2026-01-02")
        self.state(3 * 3600)
        out = self.prompt()
        self.assertIn("1. send the link to the neighbour (due Fri 02.01.)", out)
        r = self.run_("atlas", "drop", "1", "homelab-check", "3")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Dropped: send the link to the neighbour", r.stdout)
        self.assertTrue(self.is_read(f))
        self.assertEqual(self.run_("atlas", "remind").stdout, "")
        self.state(3 * 3600)
        self.assertEqual(self.prompt(), "")
        self.assertNotIn("homelab-check", self.run_("atlas", "queue", "--json").stdout)
        self.thread("homelab-check", "needs: something new\n", asked=self.now, answers={"a": "b"})
        self.state(3 * 3600)
        self.assertIn("something new", self.prompt())
        self.assertNotEqual(self.run_("atlas", "drop", "nothing-like-it").returncode, 0)

    def test_a_dropped_mail_reminder_does_not_come_back_with_the_same_report(self):
        self.report("Mail: Pay the bill by 23.12. Nice weather.\n")
        self.state(3 * 3600)
        out = self.prompt()
        self.assertIn("Pay the bill by 23.12.", out)
        self.assertNotIn("Nice weather", out)
        self.run_("atlas", "drop", "1")
        self.state(3 * 3600)
        self.assertEqual(self.prompt(), "")

    def test_silent_and_old_threads_of_the_other_machine_stay_out(self):
        peer = os.path.join(self.data, "peers", "laptop")
        self.thread("old", asked=self.now - 30 * 86400, base=peer)
        self.thread("hush", "report: none\n", asked=self.now, base=peer)
        self.thread("moved-here", "home: thispc\n", asked=self.now, base=peer)
        self.thread("answered", asked=self.now, base=peer, answers={"Music?": "a"})
        self.state(3 * 3600)
        self.assertEqual(self.prompt(), "")

    def test_more_than_eight_results_come_in_portions(self):
        for i in range(11):
            self.card(f"job-{i}", 3600 + i * 60)
        self.state(3 * 3600)
        out = self.prompt()
        self.assertIn("8. `job-7`", out)
        self.assertNotIn("job-8", out)
        self.assertIn("And 3 more", out)

    def test_show_changes_nothing(self):
        self.thread("homelab-check", "needs: press the button\n")
        self.state(5 * MIN)
        before = self.state()
        self.assertIn("press the button", self.run_("atlas", "back", "--show").stdout)
        self.assertEqual(self.state(), before)

    def test_archived_cards_keep_everything_and_are_not_unread(self):
        old, new = self.card("old-job", 20 * 86400), self.card("new-job", 60)
        text = read(old)
        day = datetime.fromtimestamp(self.now - 86400).strftime("%Y-%m-%d")
        self.assertIn("1 card moved", self.run_("results", "archive", "--before", day).stdout)
        there = os.path.join(self.results_dir, "Archive", os.path.basename(old))
        self.assertEqual(read(there), text)
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(new))
        self.assertEqual(self.run_("results", "count").stdout, "1\n")
        self.assertNotIn("old-job", self.run_("results").stdout)
        self.assertIn("(archived)", self.run_("results", "--all").stdout)
        self.assertEqual(self.run_("results", "path", "old-job").stdout.strip(), there)
        open(old, "w").close()                                          # never over a card that is there
        self.assertNotEqual(self.run_("results", "unarchive", "--last").returncode, 0)
        os.remove(old)
        self.run_("results", "unarchive", "--last")
        self.assertEqual(read(old), text)


if __name__ == "__main__":
    unittest.main()
