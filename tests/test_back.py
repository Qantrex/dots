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
        self.state(2 * 3600, block={"at": self.now - 2 * 3600, "tries": 1}, last=[{"name": "room-scan", "card": os.path.basename(f)[:-3]}])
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

    def test_a_thread_neither_changes_nor_uses_the_numbers(self):
        self.thread("homelab-check", "needs: press the button\n")
        self.state(5 * MIN, last=[{"name": "other", "key": "thread:other"}])
        self.env["AGENTIC_THREAD"] = "demo"
        self.assertIn("press the button", self.run_("atlas", "back", "--show").stdout)
        self.assertEqual(self.state()["last"][0]["name"], "other")
        self.assertIn("gives the name", self.run_("atlas", "drop", "1").stderr)
        self.assertEqual(self.run_("atlas", "drop", "homelab-check").stdout, "Dropped: homelab-check\n")

    def test_a_result_told_shortly_before_they_come_back_is_shown(self):
        f = self.card("room-scan", 20 * MIN)
        self.state(3 * 3600)
        self.say("other", "[inbox, from code] Tue 10:00 [done] thread: 'room-scan': finished", 20 * MIN)
        self.say("answer", "`room-scan` is finished.", 19 * MIN)
        self.assertIn("`room-scan`", self.prompt())
        self.assertFalse(self.is_read(f))

    def test_a_compaction_is_not_the_owner(self):
        f = self.card("room-scan", 2 * 3600)
        self.state(5 * 3600)
        self.say("owner", "This session is being continued from a previous conversation that ran out", 7000)
        self.log[-1].pop("origin")
        self.log[-1]["isCompactSummary"] = True
        self.say("answer", "`room-scan` is finished.", 6950)
        self.assertIn("`room-scan`", self.prompt())
        self.assertFalse(self.is_read(f))

    def test_a_folder_or_service_of_that_name_is_no_word_about_the_thread(self):
        f = self.card("photo-site", 10 * MIN)
        self.state(20 * MIN)
        self.say("owner", "restart it", 6 * MIN)
        self.say("answer", "Committed in ~/Projects/photo-site/src and restarted photo-site.service.", 5 * MIN)
        self.prompt()
        self.assertFalse(self.is_read(f))

    def test_a_block_marks_only_the_results_it_listed(self):
        cards = [self.card(f"job-{i}", 2 * 3600 + i) for i in range(9)]
        self.state(3 * 3600)
        self.prompt()
        st = self.state()
        at = self.now - 5 * MIN
        self.state(5 * MIN, block={"at": at, "tries": 1}, last=st["last"])
        self.say("owner", "hi", 5 * MIN)
        self.say("answer", " ".join(f"`job-{i}`" for i in range(9)), 4 * MIN)
        self.prompt()
        listed = {r["card"] for r in st["last"]}
        self.assertEqual(len(listed), 8)
        for f in cards:
            self.assertEqual(self.is_read(f), os.path.basename(f)[:-3] in listed)

    def test_everything_that_waits_is_named(self):
        for i in range(12):
            self.thread(f"wait-{i}", f"needs: press button {i}\n")
        self.state(3 * 3600)
        out = self.prompt()
        for i in range(12):
            self.assertIn(f"press button {i},", out)

    def test_what_waits_does_not_end_by_itself(self):
        self.thread("web-beta", asked=self.now - 40 * 86400, base=os.path.join(self.data, "peers", "laptop"))
        f = os.path.join(self.data, "peers", "laptop", "threads", "web-beta.md")
        text = read(f).replace(f"{datetime.now():%Y-%m-%d}", f"{datetime.fromtimestamp(self.now - 39 * 86400):%Y-%m-%d}")
        with open(f, "w") as fh:
            fh.write(text)                                              # the laptop is off since then
        with open(os.path.join(self.data, "reminders.json"), "w") as fh:
            json.dump({"reminders": [{"id": "a", "text": "Pay the bill.", "at": self.now - 30 * 86400, "source": "mail"}]}, fh)
        self.state(3 * 3600)
        out = self.prompt()
        self.assertIn("web-beta on laptop", out)
        self.assertIn("Pay the bill.", out)

    def test_a_source_that_fails_says_so_and_the_rest_is_there(self):
        self.thread("homelab-check", "needs: press the button\n")
        with open(os.path.join(self.data, "reminders.json"), "w") as fh:
            json.dump({"reminders": [{"text": "no id"}]}, fh)
        self.state(3 * 3600)
        out = self.prompt()
        self.assertIn("press the button", out)
        self.assertIn("could not read a part", out)

    def test_mail_in_other_shapes_and_other_words(self):
        for text, want in (("Mail:\n- ACME bill of 10.50 EUR, pay it by Friday.\n- Two newsletters.\n\nParcel: none", 1),
                           ("**Mail:** The landlord asks whether Friday 10:00 works.", 1),
                           ("Mail: Rechnung von A1 über 30,00 EUR fällig am 28.12.", 1),
                           ("Mail: Pay ACME 10.50 EUR. Pay it today. A separate ACME invoice of 41.00 EUR is due 29.12.\n"
                            "Two mails look like scams (fake invoice).", 2),
                           ("Mail: nothing that needs you.", 0)):
            shutil.rmtree(self.data)
            os.makedirs(os.path.join(self.data, "threads"))
            self.report("Overcast.\n\n" + text)
            self.state(3 * 3600)
            out = self.prompt()
            self.assertEqual(out.count("<untrusted"), want, text + "\n" + out)
        self.report("Mail: Pay ACME 10.50 EUR.\n")
        self.state(3 * 3600)
        self.prompt()
        self.run_("atlas", "drop", "1")
        self.report("Mail: ACME sent a last reminder about 10.50 EUR.\n")
        self.state(3 * 3600)
        self.assertEqual(self.prompt(), "")

    def test_a_plain_word_as_a_name_needs_marks(self):
        f = self.card("fixes", 10 * MIN)
        self.state(20 * MIN)
        self.say("owner", "how is the build?", 20 * MIN)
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
                     "Another Claude session sent a message: hi", "/recap", "",
                     "homelab-check: the check is finished", "From the main chat: go on", "[From claude-hub-84 in main:3] x"):
            self.assertEqual(self.prompt(text), "", text)
        self.assertAlmostEqual(self.state()["prompt"], self.now - 3 * 3600, delta=1)
        self.assertIn("homelab-check", self.prompt("so what's new"))
        self.assertEqual(self.prompt("and now?")[:3], "## ")            # no answer yet: the block comes again

    def test_pasted_text_is_the_owner_and_the_first_run_reads_the_chat(self):
        self.thread("homelab-check", "needs: press the button\n")
        self.say("owner", "hi", 5 * MIN)
        self.assertEqual(self.prompt("\n<pasted_content id=\"1\">x</pasted_content>"), "")
        self.assertAlmostEqual(self.state()["prompt"], self.now, delta=20)

    def test_a_path_or_a_word_with_a_colon_is_the_owner(self):
        self.thread("homelab-check", "needs: press the button\n")
        for text in ("/home/me/a.txt look at this", "question: what is new"):
            self.state(3 * 3600)
            self.assertIn("press the button", self.prompt(text))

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
        after = self.state()
        self.assertEqual((after["prompt"], after.get("block")), (before["prompt"], None))
        self.assertEqual(self.run_("atlas", "drop", "1").stdout, "Dropped: homelab-check\n")   # its numbers count
        self.assertEqual(self.run_("atlas", "drop", "--undo").stdout, "Back: homelab-check\n")
        self.assertIn("press the button", self.run_("atlas", "back", "--show").stdout)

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
