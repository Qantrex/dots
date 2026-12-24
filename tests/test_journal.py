#!/usr/bin/env python3
"""Tests for the privacy of silent threads (profile with `report: none`): what the owner typed there shows in none of
the tools that read Claude Code's prompt history or transcripts (journal, atlas, claude-usage, thread week and
consult), also after the thread is stopped, archived or removed. A normal thread still shows.

Run: python3 tests/test_journal.py

Runs in a throwaway HOME and XDG folders with made-up threads; `claude` is a stub.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

BIN = os.environ.get("BIN_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", ".local", "bin")
SECRET, PLAIN = "zebra", "giraffe"                 # a word only the silent thread's prompts have, and one of the normal's
NOW = time.time()


def read(path):
    with open(path, encoding="utf-8", errors="ignore") as f:
        return f.read()


class SilentThreadTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="journal-test-")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.data = os.path.join(self.dir, "data", "agentic")
        self.threads = os.path.join(self.data, "threads")
        self.profiles = os.path.join(self.data, "profiles")
        self.projects = os.path.join(self.dir, ".claude", "projects", "-tmp-demo")
        self.stubs = os.path.join(self.dir, "stubs")
        for d in (self.threads, self.profiles, self.projects, self.stubs, os.path.join(self.dir, "config", "agentic")):
            os.makedirs(d)
        with open(os.path.join(self.dir, "config", "agentic", "atlas.conf"), "w") as f:
            f.write(f"[repos]\nroots = {self.dir}/code\n")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTIC_", "CLAUDE"))}
        self.env.update(HOME=self.dir, XDG_DATA_HOME=os.path.join(self.dir, "data"),
                        XDG_STATE_HOME=os.path.join(self.dir, "state"), XDG_CACHE_HOME=os.path.join(self.dir, "cache"),
                        XDG_CONFIG_HOME=os.path.join(self.dir, "config"),
                        USAGE_HOMELAB_BIN=os.path.join(self.dir, "none"), USAGE_PEER_BIN=os.path.join(self.dir, "none"),
                        PATH=self.stubs + os.pathsep + os.environ["PATH"])
        self.profile("quiet", "none   # nothing reaches the main chat")
        self.history, self.events, self.shell = [], [], []
        self.add("hush", "s-hush", SECRET, profile="quiet", report="none")
        self.add("open", "s-open", PLAIN)

    def profile(self, name, report):
        with open(os.path.join(self.profiles, name + ".md"), "w") as f:
            f.write(f"---\nmodel: haiku\nfolder: /tmp\nreport: {report}\ndescription: A demo.\n---\nYou are a demo.\n")

    def add(self, name, sid, word, profile="", report="", at=NOW - 60):
        """A thread with a state file, a start event, two prompts in the history and a transcript with a title."""
        with open(os.path.join(self.threads, name + ".md"), "w") as f:
            f.write(f"---\nname: {name}\nfolder: /tmp\nmodel: opus\nstatus: running\n"
                    + (f"profile: {profile}\nreport: {report}\n" if profile else "")
                    + f"session: {sid}\nstarted: 2026-01-05 11:00\nupdated: 2026-01-05 11:00\n---\n\n## Goal\ndemo\n")
        self.events.append(dict({"thread": name, "session": sid, "event": "start", "ts": at - 100, "model": "opus"},
                                **({"profile": profile} if profile else {})))
        self.typed(sid, word, at)
        self.shell.append((at, f'thread send {name} "{word} from the shell"'))
        self.save()

    def typed(self, sid, word, at=NOW - 60):
        texts = [f"no, that's wrong, the {word} goes first", f"and the second {word}"]
        self.history += [{"display": t, "pastedContents": {}, "project": f"/tmp/{word}", "sessionId": sid,
                          "timestamp": int((at + i) * 1000)} for i, t in enumerate(texts)]
        stamp = lambda s: time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(s))
        with open(os.path.join(self.projects, sid + ".jsonl"), "w") as f:
            for e in [{"type": "ai-title", "aiTitle": f"Talk about the {word}"}] + [
                    x for i, t in enumerate(texts) for x in (
                        {"type": "user", "timestamp": stamp(at + i), "message": {"role": "user", "content": t}},
                        {"type": "assistant", "timestamp": stamp(at + i), "requestId": f"{sid}{i}", "message": {
                            "id": f"{sid}{i}", "model": "claude-opus-5-5", "content": [{"type": "text", "text": "ok"}],
                            "usage": {"input_tokens": 1000, "output_tokens": 1000}}})]:
                f.write(json.dumps(e) + "\n")
        self.save()

    def save(self):
        for path, lines in ((os.path.join(self.dir, ".claude", "history.jsonl"), map(json.dumps, self.history)),
                            (os.path.join(self.data, "durations.jsonl"), map(json.dumps, self.events)),
                            (os.path.join(self.dir, ".zsh_history"), (f": {int(t)}:0;{c}" for t, c in self.shell))):
            with open(path, "w") as f:
                f.write("".join(l + "\n" for l in lines))
        with open(os.path.join(self.stubs, "claude"), "w") as f:
            f.write("#!/bin/sh\ncat <<'X'\n" + json.dumps([
                {"name": f"Talk about the {w}", "kind": "interactive", "status": "blocked", "cwd": "/tmp", "sessionId": s}
                for s, w in (("s-hush", SECRET), ("s-open", PLAIN))]) + "\nX\n")
        os.chmod(f.name, 0o755)

    def run_tool(self, tool, *args, rc=0):
        r = subprocess.run([sys.executable, os.path.join(BIN, tool), *args], capture_output=True, text=True,
                           env=self.env)
        self.assertEqual(r.returncode, rc, f"{tool} {args}: {r.stderr}")
        return r.stdout + r.stderr

    def atlas(self, code):
        r = subprocess.run([sys.executable, "-c", "from importlib.machinery import SourceFileLoader; a = "
                            f"SourceFileLoader('atlas', {os.path.join(BIN, 'atlas')!r}).load_module(); print({code})"],
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def outputs(self):
        """What every reader prints: {name: text}."""
        day = lambda t: time.strftime("%Y-%m-%d", time.localtime(t))
        since = ("--since", day(NOW - 86400))
        out = {"journal": "".join(self.run_tool("journal", d) for d in dict.fromkeys((day(NOW - 60), day(NOW)))),
               "journal search": self.run_tool("journal", "search", "the"),
               "atlas sessions": self.atlas("a.sessions()[0]"), "atlas queue": self.atlas("a.session_items()"),
               "claude-usage": self.run_tool("claude-usage", "report"),
               "week": self.run_tool("thread", "week", *since) + self.run_tool("thread", "week", *since, "--json")}
        self.run_tool("thread", "consult", *since)
        packs = os.path.join(self.data, "consult")
        out["consult"] = "".join(read(os.path.join(packs, f)) for f in sorted(os.listdir(packs)))
        cache = os.path.join(self.dir, "cache")
        out["caches"] = "".join(read(os.path.join(d, f))
                                for d, _, fs in os.walk(cache) for f in fs)
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(NOW - 60))
        for sid in ("s-hush", "s-open"):
            out["around " + sid] = self.run_tool("thread", "consult", "--around", when, "--session", sid)
        return out

    def check(self):
        out = self.outputs()
        for k, text in out.items():
            self.assertNotIn(SECRET, text, k)
        for k in ("journal", "journal search", "atlas sessions", "atlas queue", "claude-usage", "consult", "caches",
                  "around s-open"):
            self.assertIn(PLAIN, out[k], k)
        return out

    def status(self, name, status):
        p = os.path.join(self.threads, name + ".md")
        text = read(p).replace("status: running", "status: " + status)
        with open(p, "w") as f:
            f.write(text)

    def test_running(self):
        out = self.check()
        self.assertIn("## Claude (2 prompts)", out["journal"])
        self.assertIn('thread … (silent thread)', out["journal"])
        self.assertIn(f'thread send open "{PLAIN}', out["journal"])

    def test_shell_lines_however_the_name_is_written(self):
        self.shell += [(NOW - 60, c) for c in (f'thread send Hush "{SECRET}"', f"thread send hush_ {SECRET}",
                                               f'echo "{SECRET}" | thread send hush x', f"thread answer 'HUSH' {SECRET}",
                                               f'tmux send-keys -t main:hush "{SECRET}" Enter')]
        self.save()
        self.check()

    def test_a_state_file_that_lost_its_front_matter(self):
        os.remove(os.path.join(self.profiles, "quiet.md"))
        self.events = [e for e in self.events if e["thread"] != "hush"]
        self.shell = [s for s in self.shell if "hush" not in s[1]]
        self.save()
        os.makedirs(os.path.join(self.threads, ".run"), exist_ok=True)
        with open(os.path.join(self.threads, ".run", "hush.fm.json"), "w") as f:
            json.dump({"name": "hush", "session": "s-hush", "profile": "quiet", "report": "none"}, f)
        with open(os.path.join(self.threads, "hush.md"), "w") as f:
            f.write("## Goal\ndemo\n")
        self.check()

    def test_odd_events_and_an_unreadable_profile(self):
        """Odd data stops nothing, and an unreadable profile's sessions are left out but not noted for good."""
        self.events += [{"thread": ["x"], "session": "a", "ts": 1}, {"thread": "x", "session": ["a"], "ts": 1},
                        {"thread": "x", "session": "b", "profile": 5, "ts": 1}]
        self.save()
        p = os.path.join(self.profiles, "open.md")
        with open(p, "wb") as f:
            f.write(b"---\nreport: \xff\n---\n")
        self.assertEqual(self.run_tool("thread", "silent-sessions").split(), ["s-hush", "s-open"])
        os.remove(p)
        self.check()

    def test_stopped_and_archived(self):
        for s in ("stopped", "archived"):
            self.status("hush", s)
            self.check()

    def test_removed_with_its_state_file(self):
        os.remove(os.path.join(self.threads, "hush.md"))
        self.check()

    def test_removed_with_its_state_file_and_its_profile(self):
        self.run_tool("thread", "rm", "hush")
        self.assertFalse(os.path.exists(os.path.join(self.threads, "hush.md")))
        os.remove(os.path.join(self.profiles, "quiet.md"))
        self.check()
        self.events = [e for e in self.events if e["thread"] != "hush"]    # and with its events gone
        self.save()
        out = self.outputs()
        for k in ("journal search", "week", "consult", "around s-hush", "claude-usage"):
            if k == "journal search":                                      # its name is unknown then, its session isn't
                self.assertNotIn(f"claude  {SECRET}", out[k])
                self.assertNotIn("goes first", "".join(l for l in out[k].splitlines() if SECRET in l))
            else:
                self.assertNotIn(SECRET, out[k], k)

    def test_the_session_after_a_clear(self):
        """The start hook notes the new session's id; no event or state file knows it."""
        self.typed("s-cleared", SECRET)
        with open(os.path.join(self.data, "silent-sessions"), "a") as f:
            f.write("s-cleared\n")
        self.check()

    def test_the_earlier_session_of_a_resumed_one(self):
        p = os.path.join(self.threads, "hush.md")
        with open(p, "a") as f:
            f.write("\n## Where things are\n- Earlier session: s-first (started 2026-01-04, ended)\n")
        self.typed("s-first", SECRET)
        self.check()

    def test_a_copy_from_the_other_machine(self):
        d = os.path.join(self.data, "peers", "pc", "threads")
        os.makedirs(d)
        shutil.move(os.path.join(self.threads, "hush.md"), os.path.join(d, "hush.md"))
        self.events = [e for e in self.events if e["thread"] != "hush"]
        self.shell = [s for s in self.shell if "hush" not in s[1]]
        self.save()
        self.check()

    def test_journal_shows_no_prompts_when_thread_cant_say(self):
        os.makedirs(os.path.join(self.data, "silent-sessions"))              # unreadable: a folder
        for args in (("search", "the"), (time.strftime("%Y-%m-%d", time.localtime(NOW - 60)),)):
            out = self.run_tool("journal", *args)
            self.assertNotIn(SECRET, out)
            self.assertNotIn(PLAIN, out)
            self.assertIn("Claude prompts left out", out)
        self.assertNotIn(SECRET, self.atlas("a.sessions()[0]"))
        self.assertNotIn(SECRET, self.run_tool("claude-usage", "report"))

    def test_the_list_names_only_the_silent_ones(self):
        j = json.loads(self.run_tool("thread", "silent-sessions", "--json"))
        self.assertEqual((j["sessions"], j["names"]), (["s-hush"], ["hush", "quiet"]))
        self.assertEqual(self.run_tool("thread", "silent-sessions"), "s-hush\n")


if __name__ == "__main__":
    unittest.main()
