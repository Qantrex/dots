#!/usr/bin/env python3
"""Tests for bin/.local/bin/atlas: `atlas queue` lists threads that sit paused mid-job.

Run: python3 tests/test_atlas.py

Runs in a throwaway HOME and XDG folders; only the thread part of the queue is called, no other source.
"""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ATLAS = os.environ.get("ATLAS_BIN") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", ".local",
                                                    "bin", "atlas")


class SchoolSyncGuardTest(unittest.TestCase):
    """The scheduled `moodle sync` writes vault notes only into a synced vault (`vault-sync ready`): on 2026-12-07
    one ran against a stale vault and made 11 conflicts."""
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="atlas-test-")
        self.stubs = os.path.join(self.dir, "stubs")
        local = os.path.join(self.dir, ".local", "bin")
        os.makedirs(self.stubs)
        os.makedirs(local)
        self.log = os.path.join(self.dir, "moodle.log")
        self.ready = os.path.join(self.dir, "ready")
        for path, body in {
            os.path.join(self.stubs, "moodle"): f'''echo "$1" >> {self.log}
case "$1" in list) echo "[]" ;; due) echo '{{"items": []}}' ;; esac''',
            os.path.join(local, "vault-sync"): f'[ "$1" = ready ] && [ -e {self.ready} ]',
        }.items():
            with open(path, "w") as f:
                f.write("#!/bin/sh\n" + body + "\n")
            os.chmod(path, 0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("AGENTIC_")}
        self.env.update(HOME=self.dir, XDG_DATA_HOME=os.path.join(self.dir, "data"),
                        XDG_STATE_HOME=os.path.join(self.dir, "state"), XDG_CACHE_HOME=os.path.join(self.dir, "cache"),
                        XDG_CONFIG_HOME=os.path.join(self.dir, "config"),
                        PATH=self.stubs + os.pathsep + os.environ["PATH"])

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def refresh(self):
        code = ("from importlib.machinery import SourceFileLoader; "
                f"SourceFileLoader('atlas', {ATLAS!r}).load_module().school_refresh()")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.log) as f:
            return f.read().split()

    def test_no_note_sync_into_a_vault_that_is_not_synced(self):
        self.assertEqual(self.refresh(), ["list", "due"])               # the cache is refreshed, the notes not
        open(self.ready, "w").close()
        os.remove(self.log)
        self.assertEqual(self.refresh(), ["list", "due", "sync"])


class ParkedTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="atlas-test-")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("AGENTIC_")}
        self.env.update(HOME=self.dir, XDG_DATA_HOME=os.path.join(self.dir, "data"),
                        XDG_STATE_HOME=os.path.join(self.dir, "state"), XDG_CACHE_HOME=os.path.join(self.dir, "cache"),
                        XDG_CONFIG_HOME=os.path.join(self.dir, "config"))
        self.data = os.path.join(self.dir, "data", "agentic")
        self.progress = os.path.join(self.dir, "state", "agentic", "progress")
        os.makedirs(os.path.join(self.data, "threads"))
        os.makedirs(self.progress)
        self.t0 = time.time() - 86400

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def thread(self, name, status="running", extra="", last_line="Half done, the rest after the owner looks."):
        with open(os.path.join(self.data, "threads", name + ".md"), "w") as f:
            f.write(f"---\nname: {name}\nfolder: /tmp\nmodel: opus\nstatus: {status}\n{extra}---\n\n## Goal\nx\n")
        with open(os.path.join(self.progress, name + ".json"), "w") as f:
            json.dump({"name": name, "state": "paused", "detail": last_line, "at": self.t0}, f)

    def events(self, rows):
        with open(os.path.join(self.data, "durations.jsonl"), "w") as f:
            for name, event, label, detail, sec in rows:
                f.write(json.dumps({"ts": self.t0 + sec, "thread": name, "event": event, "label": label,
                                    "detail": detail}) + "\n")

    def items(self):
        code = ("import sys, json; from importlib.machinery import SourceFileLoader; "
                f"a = SourceFileLoader('atlas', {ATLAS!r}).load_module(); print(json.dumps(a.thread_items()))")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return {i["text"].split(":")[0]: i for i in json.loads(r.stdout)}

    def test_a_thread_paused_mid_job_is_parked_until_resumed_or_archived(self):
        for n in ("parked", "resumed", "finished", "archived", "stopped", "noted", "hush"):
            self.thread(n, status={"archived": "archived", "stopped": "stopped"}.get(n, "running"),
                        extra="needs: look at the render\n" if n == "noted" else
                        "report: none\n" if n == "hush" else "")
        self.events([(n, "step", "", "", 0) for n in ("parked", "resumed", "finished", "archived", "stopped",
                                                      "noted", "hush")] +
                    [("parked", "stop", "paused", "9/10", 60), ("resumed", "stop", "paused", "2/5", 60),
                     ("resumed", "resume", "", "", 120), ("finished", "stop", "done", "5/5", 60),
                     ("archived", "stop", "paused", "1/3", 60), ("stopped", "stop", "paused", "1/3", 60),
                     ("noted", "stop", "paused", "1/3", 60), ("hush", "stop", "paused", "4/6", 60)])
        items = self.items()
        self.assertEqual(sorted(i for i, x in items.items() if x["level"] == "parked"), ["hush", "parked"])
        self.assertIn("parked since ", items["parked"]["text"])
        self.assertIn("at 9/10: Half done, the rest after the owner looks.", items["parked"]["text"])
        self.assertEqual(items["parked"]["detail"], "thread resume parked")
        self.assertNotIn("Half done", items["hush"]["text"])         # a silent thread shows no words
        self.assertEqual(items["noted"]["level"], "needs")            # listed once, for what it needs


class QueueSessionsTest(unittest.TestCase):
    """`atlas queue`: how long this session lasts (`thread session`), and each blocked session once. Until 2026-12-24
    two functions shared one name: the first line never showed and blocked sessions came twice."""
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="atlas-test-")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        stubs = os.path.join(self.dir, "stubs")
        os.makedirs(stubs)
        agents = [{"name": "demo", "kind": "interactive", "status": "blocked", "cwd": "/tmp", "sessionId": "s1"},
                  {"name": "other", "kind": "interactive", "status": "busy", "cwd": "/tmp", "sessionId": "s2"}]
        for name, body in (("claude", f"echo '{json.dumps(agents)}'"),
                           ("thread", '[ "$1 $2" = "session --line" ] && cat "$HOME/line"'), ("moodle", "echo '[]'")):
            with open(os.path.join(stubs, name), "w") as f:
                f.write("#!/bin/sh\n" + body + "\n")
            os.chmod(f.name, 0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("AGENTIC_")}
        self.env.update(HOME=self.dir, PATH=stubs + os.pathsep + os.environ["PATH"],
                        **{f"XDG_{k}_HOME": os.path.join(self.dir, k.lower()) for k in ("DATA", "STATE", "CACHE", "CONFIG")})

    def queue(self, line, *args):
        with open(os.path.join(self.dir, "line"), "w") as f:
            f.write(line + "\n")
        r = subprocess.run([sys.executable, ATLAS, "queue", *args], capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_the_session_end_and_each_blocked_session_show_once(self):
        out = self.queue("session ends 23:00, 2 h left")
        self.assertEqual(out.count("session ends 23:00, 2 h left"), 1, out)
        self.assertEqual(out.count("demo (interactive)"), 1, out)
        self.assertNotIn("other", out)
        items = json.loads(self.queue("session ends 23:00, 2 h left", "--json"))["items"]
        self.assertEqual(sorted((i["source"], i["text"]) for i in items if "session" in i["source"] + i["detail"]),
                         [("session", "demo (interactive)"), ("workflow", "session ends 23:00, 2 h left")])

    def test_no_line_without_a_session_end(self):
        self.assertNotIn("thread session", self.queue(""))


class ConsultDueTest(unittest.TestCase):
    """A consult closed on the other machine counts here too: its record comes with the repo (consult 2026-12-21)."""
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="atlas-test-")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("AGENTIC_")}
        self.env.update(HOME=self.dir, XDG_DATA_HOME=os.path.join(self.dir, "data"))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def put(self, path, data):
        path = os.path.join(self.dir, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            json.dump(data, f)

    def due(self):
        code = ("import json; from importlib.machinery import SourceFileLoader; "
                f"print(json.dumps(SourceFileLoader('atlas', {ATLAS!r}).load_module().consult_items()))")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return [x["text"] for x in json.loads(r.stdout)]

    def test_the_newest_record_of_either_machine_decides(self):
        rec = lambda date, days: {"date": date, "until": time.time() - days * 86400}
        self.assertEqual(self.due(), ["workflow consult due (none held yet)"])
        self.put("data/agentic/consult/consults.json", [rec("2026-01-02", 12)])
        self.assertEqual(self.due(), ["workflow consult due (last: 2026-01-02)"])
        self.put("Projects/agentic-workflow/consults/2026-01-12.json", rec("2026-01-12", 2))
        self.assertEqual(self.due(), [])


class KnownFailedTest(unittest.TestCase):
    """Four TPM units fail with systemd 263 and mkinitcpio 42.2-1 only: not a problem to list, until that version is gone."""
    TPM = ["systemd-pcrlogin@1000.service", "systemd-pcrproduct.service", "systemd-tpm2-setup-early.service"]

    def problems(self, version, units):
        loader = importlib.machinery.SourceFileLoader("atlas_known", ATLAS)
        spec = importlib.util.spec_from_loader("atlas_known", loader)
        atlas = importlib.util.module_from_spec(spec)
        with mock.patch.object(sys, "dont_write_bytecode", True):
            loader.exec_module(atlas)
        out = {"pacman -Q mkinitcpio": f"mkinitcpio {version}\n",
               "systemctl --failed --no-legend --plain": "".join(f"{u} loaded failed failed x\n" for u in units)}
        with mock.patch.object(atlas, "sh", lambda cmd, timeout=20: out.get(cmd, "")):
            return atlas.services()

    def test_hidden_from_the_problems_but_not_from_the_details(self):
        md, problems = self.problems("42.2-1", self.TPM + ["nginx.service"])
        self.assertEqual(problems, ["failed unit nginx.service"])
        self.assertIn("Known and harmless (see KNOWN_FAILED in atlas): systemd-pcrlogin@1000.service", md)

    def test_listed_again_with_any_other_version(self):
        self.assertEqual(self.problems("42.3-1", self.TPM)[1], [f"failed unit {u}" for u in self.TPM])

    def test_other_tpm_units_stay_listed(self):
        self.assertEqual(self.problems("42.2-1", ["systemd-tpm2-setup.service"])[1], ["failed unit systemd-tpm2-setup.service"])


if __name__ == "__main__":
    unittest.main()
