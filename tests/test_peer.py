"""peer send: long messages arrive whole, and nothing is ever cut without the sender being told. A stub ssh runs
the remote command locally in a throwaway HOME, with the real inbox (or an old one) in its ~/.local/bin."""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

BIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", ".local", "bin")


class PeerSendTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.stubs = os.path.join(self.dir, "stubs")
        self.local = os.path.join(self.dir, ".local", "bin")
        os.makedirs(self.stubs)
        os.makedirs(self.local)
        shutil.copy(os.path.join(BIN, "inbox"), self.local)
        # ssh [-o ...] <host> <command>: the command runs here, as the remote shell would.
        with open(os.path.join(self.stubs, "ssh"), "w") as f:
            f.write('#!/bin/bash\nwhile [ "$1" = -o ]; do shift 2; done\nshift\nexec bash -c "$*"\n')
        with open(os.path.join(self.local, "claude"), "w") as f:
            f.write("#!/bin/sh\necho '[]'\n")                     # no main chat: the wake just queues
        for p in (os.path.join(self.stubs, "ssh"), os.path.join(self.local, "claude")):
            os.chmod(p, 0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTIC_", "CLAUDE", "TMUX"))}
        self.env.update(HOME=self.dir, XDG_STATE_HOME=os.path.join(self.dir, "state"),
                        PATH=self.stubs + os.pathsep + os.environ["PATH"])

    def tearDown(self):
        shutil.rmtree(self.dir)

    def send(self, text):
        return subprocess.run([os.path.join(BIN, "peer"), "send", "demo-host", text], capture_output=True,
                              text=True, env=self.env, timeout=30)

    def stored(self):
        with open(os.path.join(self.dir, "state", "agentic", "inbox.jsonl")) as f:
            return [json.loads(line)["text"] for line in f]

    def test_a_long_message_arrives_whole(self):
        text = "Start. " + "word " * 600 + "End."
        r = self.send(text)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("cut", r.stderr)
        self.assertEqual(self.stored(), [text])

    def test_too_long_is_refused_whole(self):
        r = self.send("z" * 4001)
        self.assertEqual(r.returncode, 1)
        self.assertIn("4001 characters; a peer message holds 4000. Nothing sent", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "state", "agentic", "inbox.jsonl")))

    def test_an_older_inbox_there_is_named(self):
        with open(os.path.join(self.local, "inbox")) as f:
            old = f.read().replace("--long", "--lng")
        with open(os.path.join(self.local, "inbox"), "w") as f:
            f.write(old)
        r = self.send("q" * 600)
        self.assertIn("demo-host has an older inbox that keeps only 400 characters", r.stderr)
        self.assertEqual(self.send("short").stderr, "")                  # short messages: nothing to say



class PeerOutboxTest(unittest.TestCase):
    """A send that can't get through is kept on the sender and collected by the other machine, once, even when the
    collect is cut off. Two throwaway homes: the sender's (A) and the collector's (B); the stub ssh runs a command
    in A, or hangs the way a Tailscale SSH check or a dead link does."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.a, self.b = os.path.join(self.dir, "a"), os.path.join(self.dir, "b")
        stubs = os.path.join(self.dir, "stubs")
        os.makedirs(stubs)
        for home in (self.a, self.b):
            local = os.path.join(home, ".local", "bin")
            os.makedirs(local)
            for name in ("inbox", "peer"):
                shutil.copy(os.path.join(BIN, name), local)
            with open(os.path.join(local, "claude"), "w") as f:
                f.write("#!/bin/sh\necho '[]'\n")
            os.chmod(os.path.join(local, "claude"), 0o755)
        with open(os.path.join(stubs, "ssh"), "w") as f:
            f.write('#!/bin/bash\nwhile [ "$1" = -o ]; do shift 2; done\nshift\n'
                    'case $SSH_MODE in\n'
                    '  check) echo "# Tailscale SSH requires an additional check." >&2; sleep 30 ;;\n'
                    '  hang) sleep 30 ;;\n'
                    '  down) exit 255 ;;\n'
                    '  nodone) [[ $* == *outbox-done* ]] && exit 255 ;;&\n'
                    '  *) HOME=$REMOTE XDG_STATE_HOME=$REMOTE/state exec bash -c "$*" ;;\n'
                    'esac\n')
        os.chmod(os.path.join(stubs, "ssh"), 0o755)
        base = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTIC_", "CLAUDE", "TMUX", "XDG_"))}
        base["PATH"] = stubs + os.pathsep + os.environ["PATH"]
        self.env = {h: dict(base, HOME=h, XDG_STATE_HOME=os.path.join(h, "state"), XDG_CONFIG_HOME=os.path.join(h, "conf"))
                    for h in (self.a, self.b)}
        os.makedirs(os.path.join(self.b, "conf", "peer"))
        with open(os.path.join(self.b, "conf", "peer", "collect"), "w") as f:
            f.write("# hosts to collect from\nsender-host laptop\n")

    def tearDown(self):
        shutil.rmtree(self.dir)

    def peer(self, home, *args, mode="", timeout=30, **extra):
        env = dict(self.env[home], SSH_MODE=mode, REMOTE=self.a, **extra)
        return subprocess.run([os.path.join(home, ".local", "bin", "peer"), *args], capture_output=True, text=True,
                              env=env, timeout=timeout)

    def kept(self):
        box = os.path.join(self.a, "state", "peer", "outbox", "laptop")
        return [open(os.path.join(box, f)).read() for f in sorted(os.listdir(box))] if os.path.isdir(box) else []

    def inbox_b(self):
        try:
            with open(os.path.join(self.b, "state", "agentic", "inbox.jsonl")) as f:
                return [json.loads(l) for l in f]
        except OSError:
            return []

    def test_a_tailscale_check_or_a_hang_is_cut_off_and_the_message_kept(self):
        text = "line one\n'quotes' $(not run) and `ticks`"
        start = time.time()
        r = self.peer(self.a, "send", "laptop", text, mode="check")
        self.assertLess(time.time() - start, 10)                                 # seen, not waited out
        self.assertEqual(r.returncode, 75, r.stderr)
        self.assertIn("wants a Tailscale SSH check", r.stderr)
        self.assertNotIn("To authenticate", r.stderr)
        r = self.peer(self.a, "send", "laptop", "second", mode="hang", PEER_TIMEOUT="2")
        self.assertEqual(r.returncode, 75, r.stderr)
        self.assertIn("did not finish within 2 s", r.stderr)
        self.assertEqual(self.kept(), [text, "second"])

    def test_usage_runs_only_claude_usage_dollars_there_and_says_75_when_not_reached(self):
        local = os.path.join(self.a, ".local", "bin", "claude-usage")
        with open(local, "w") as f:
            f.write('#!/bin/sh\necho "{\\"args\\": \\"$*\\"}"\n')
        os.chmod(local, 0o755)
        r = self.peer(self.b, "usage", "sender-host", "1765000000")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), {"args": "dollars --since 1765000000"})
        for bad in (("usage", "sender-host", "1765000000; rm -rf x"), ("usage", "a b", "1"), ("usage", "sender-host")):
            self.assertNotEqual(self.peer(self.b, *bad).returncode, 0)
        self.assertEqual(self.peer(self.b, "usage", "sender-host", "1", mode="hang", PEER_TIMEOUT="2").returncode, 75)
        r = self.peer(self.b, "usage", "sender-host", "1", mode="down")
        self.assertEqual(r.returncode, 75)
        self.assertIn("unreachable", r.stderr)

    def test_collect_delivers_once_and_a_cut_collect_loses_nothing(self):
        self.peer(self.a, "send", "laptop", "kept one", mode="check")
        self.peer(self.a, "send", "laptop", "kept two", mode="check")
        r = self.peer(self.b, "collect", "--all", mode="nodone")                 # added, but the delete is cut off
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(len(self.kept()), 2)
        self.assertEqual([e["text"] for e in self.inbox_b()], ["kept one", "kept two"])
        r = self.peer(self.b, "collect", "--all")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.kept(), [])
        got = self.inbox_b()
        self.assertEqual([e["text"] for e in got], ["kept one", "kept two"])     # still once each
        self.assertTrue(all(e["untrusted"] and e["source"] == os.uname().nodename for e in got), got)
        self.assertEqual(self.peer(self.b, "collect", "--all").stdout, "")       # nothing left
        self.assertEqual(len(self.inbox_b()), 2)

    def test_a_send_that_arrived_and_was_kept_too_is_added_once(self):
        """A send cut off after the other side stored it is kept as well: collecting it adds nothing."""
        r = subprocess.run([os.path.join(self.b, ".local", "bin", "inbox"), "add", "--key=sender-1", "info", "sender",
                            "arrived"], capture_output=True, text=True, env=self.env[self.b])
        self.assertEqual(r.returncode, 0, r.stderr)
        box = os.path.join(self.a, "state", "peer", "outbox", "laptop")
        os.makedirs(box)
        with open(os.path.join(box, "sender-1"), "w") as f:
            f.write("arrived")
        self.assertEqual(self.peer(self.b, "collect", "sender-host").returncode, 0)
        self.assertEqual([e["text"] for e in self.inbox_b()], ["arrived"])
        self.assertEqual(self.kept(), [])


if __name__ == "__main__":
    unittest.main()
