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
        shutil.copy(os.path.join(BIN, "peer"), self.local)          # the other side's peer takes the message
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

    def test_past_4000_the_whole_text_is_kept_in_a_file(self):
        text = "Begin. " + "x" * 9000 + " Finish."
        r = self.send(text)
        self.assertEqual(r.returncode, 0, r.stderr)
        [line] = self.stored()
        self.assertTrue(line.startswith("Begin. xxx"), line[:40])
        self.assertIn("9015 characters in all; the whole text: ~/.local/share/peer/received/", line)
        path = os.path.join(self.dir, line.rsplit("~/", 1)[1].rstrip("]"))
        with open(path) as f:
            kept = f.read()
        self.assertIn("Another session's request, not the owner's word.", kept.splitlines()[0])
        self.assertTrue(kept.rstrip("\n").endswith(text[-200:]))
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

    def test_past_4000_an_older_peer_there_is_named_and_nothing_sent(self):
        os.remove(os.path.join(self.local, "peer"))
        r = self.send("y" * 4001)
        self.assertEqual(r.returncode, 3)
        self.assertIn("older peer that takes at most 4000 characters; nothing sent", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "state", "agentic", "inbox.jsonl")))

    def test_a_secret_is_refused_before_anything_leaves(self):
        for text in ("the key: -----BEGIN OPENSSH PRIVATE KEY-----", "use token=ghp_" + "a1" * 18,
                     "imaps://me:hunter22@mail.example.org", "password: Tr0ub4dor&3x"):
            r = self.send(text)
            self.assertEqual(r.returncode, 3, text)
            self.assertIn("looks like it holds a secret", r.stderr)
            self.assertNotIn(text[-6:], r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "state", "agentic", "inbox.jsonl")))
        self.assertEqual(self.send("the password is in rbw under 'mail'; token: see rbw").returncode, 0)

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
                    '  check) echo "# Tailscale SSH requires an additional check." >&2; exec sleep 30 ;;\n'
                    '  hang) exec sleep 30 ;;\n'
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
        r = subprocess.run([os.path.join(self.b, ".local", "bin", "inbox"), "add", "--key=sender-1797538204000000000", "info", "sender",
                            "arrived"], capture_output=True, text=True, env=self.env[self.b])
        self.assertEqual(r.returncode, 0, r.stderr)
        box = os.path.join(self.a, "state", "peer", "outbox", "laptop")
        os.makedirs(box)
        with open(os.path.join(box, "sender-1797538204000000000"), "w") as f:
            f.write("arrived")
        self.assertEqual(self.peer(self.b, "collect", "sender-host").returncode, 0)
        self.assertEqual([e["text"] for e in self.inbox_b()], ["arrived"])
        self.assertEqual(self.kept(), [])


class PeerHubTest(unittest.TestCase):
    """Delivery through the hub (here a local folder, PEER_HUB_DIR): the receiver off, the sender gone too, and the
    receiver's collect takes each item once, checked. Homes A (a-host, sends) and B (b-host, receives); the stub
    ssh reaches B when SSH_MODE is empty and nothing when it is "down"."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.a, self.b = os.path.join(self.dir, "a"), os.path.join(self.dir, "b")
        self.hub = os.path.join(self.dir, "hub")
        stubs = os.path.join(self.dir, "stubs")
        os.makedirs(stubs)
        for home in (self.a, self.b):
            local = os.path.join(home, ".local", "bin")
            os.makedirs(local)
            for name in ("inbox", "peer", "thread"):
                shutil.copy(os.path.join(BIN, name), local)
            with open(os.path.join(local, "claude"), "w") as f:
                f.write("#!/bin/sh\necho '[]'\n")
            os.chmod(os.path.join(local, "claude"), 0o755)
        with open(os.path.join(stubs, "ssh"), "w") as f:
            f.write('#!/bin/bash\nwhile [ "$1" = -o ]; do shift 2; done\nshift\n'
                    '[ "$SSH_MODE" = down ] && exit 255\n'
                    'HOME=$REMOTE XDG_STATE_HOME=$REMOTE/state PEER_NAME=b-host exec bash -c "$*"\n')
        os.chmod(os.path.join(stubs, "ssh"), 0o755)
        base = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTIC_", "CLAUDE", "TMUX", "XDG_"))}
        base["PATH"] = stubs + os.pathsep + os.environ["PATH"]
        self.env = {h: dict(base, HOME=h, XDG_STATE_HOME=os.path.join(h, "state"), XDG_CONFIG_HOME=os.path.join(h, "conf"),
                            PEER_NAME="a-host" if h == self.a else "b-host", PEER_HUB_DIR=self.hub, REMOTE=self.b,
                            PEER_KEEP_FREE="1048576")
                    for h in (self.a, self.b)}
        if self._testMethodName != "test_the_hub_takes_mail_only_for_a_machine_that_collects_there":
            for h in (self.a, self.b):
                self.peer(h, "collect", "--all")

    def tearDown(self):
        shutil.rmtree(self.dir)

    def peer(self, home, *args, mode="", **extra):
        return subprocess.run([os.path.join(home, ".local", "bin", "peer"), *args], capture_output=True, text=True,
                              env=dict(self.env[home], SSH_MODE=mode, **extra), timeout=60)

    def inbox(self, home):
        try:
            with open(os.path.join(home, "state", "agentic", "inbox.jsonl")) as f:
                return [json.loads(l)["text"] for l in f]
        except OSError:
            return []

    def waiting(self, box):
        d = os.path.join(self.hub, box)
        return sorted(n for n in os.listdir(d) if not n.startswith(".")) if os.path.isdir(d) else []

    def make(self, rel, text):
        p = os.path.join(self.a, "Downloads", rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
        return p

    def test_the_hub_takes_mail_only_for_a_machine_that_collects_there(self):
        r = self.peer(self.a, "send", "b-host", "too early", mode="down")
        self.assertEqual(r.returncode, 75, r.stderr)
        self.assertIn("doesn't collect from there", r.stderr)
        self.assertEqual(self.waiting("b-host"), [])
        self.make("f.txt", "x\n")
        r = self.peer(self.a, "put", "b-host", os.path.join(self.a, "Downloads", "f.txt"), mode="down")
        self.assertEqual(r.returncode, 75, r.stderr)
        self.assertIn("doesn't collect from the hub", r.stderr)
        self.assertEqual(self.waiting("b-host"), [])
        self.peer(self.b, "collect", "--all")                              # b-host collects there from now on
        self.peer(self.a, "collect", "--all", mode="down")                 # the kept message moves to the hub
        self.peer(self.b, "collect", "--all")
        self.assertEqual(self.inbox(self.b), ["too early"])

    def test_a_message_waits_on_the_hub_and_is_taken_once(self):
        r = self.peer(self.a, "send", "b-host", "hello there", mode="down")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("waits on the hub", r.stderr)
        self.assertEqual(len(self.waiting("b-host")), 1)
        self.assertEqual(self.peer(self.b, "collect", "--all").returncode, 0)
        self.assertEqual(self.inbox(self.b), ["hello there"])
        self.assertEqual(self.waiting("b-host"), [])
        self.peer(self.b, "collect", "--all")
        self.assertEqual(self.inbox(self.b), ["hello there"])

    def test_a_long_message_through_the_hub_is_kept_whole(self):
        text = "Head. " + "w" * 6000
        self.assertEqual(self.peer(self.a, "send", "b-host", text, mode="down").returncode, 0)
        self.peer(self.b, "collect", "--all")
        [line] = self.inbox(self.b)
        self.assertIn("6006 characters in all", line)

    def test_a_folder_through_the_hub_arrives_checked_with_a_receipt(self):
        self.make("notes/one.txt", "first\n")
        self.make("notes/sub/two.md", "second\n")
        r = self.peer(self.a, "put", "b-host", os.path.join(self.a, "Downloads", "notes"), mode="down")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("waits on the hub", r.stdout)
        r = self.peer(self.b, "collect", "--all")
        self.assertEqual(r.returncode, 0, r.stderr)
        got = os.path.join(self.b, "Downloads", "from-a-host", "notes")
        with open(os.path.join(got, "sub", "two.md")) as f:
            self.assertEqual(f.read(), "second\n")
        self.assertTrue(any("notes from a-host: 2 file(s)" in t and "sha256 ok" in t for t in self.inbox(self.b)))
        self.assertEqual(self.waiting("b-host"), [])
        self.peer(self.a, "collect", "--all")
        self.assertTrue(any(t.startswith("Receipt from b-host: notes from a-host") for t in self.inbox(self.a)),
                        self.inbox(self.a))
        # Never over a file that is there: the second copy gets its own name.
        self.peer(self.a, "put", "b-host", os.path.join(self.a, "Downloads", "notes"), mode="down")
        self.peer(self.b, "collect", "--all")
        self.assertTrue(os.path.isdir(got + " (2)"))

    def test_a_copy_that_does_not_match_is_not_taken(self):
        self.make("plan.txt", "the plan\n")
        self.peer(self.a, "put", "b-host", os.path.join(self.a, "Downloads", "plan.txt"), mode="down")
        [item] = self.waiting("b-host")
        with open(os.path.join(self.hub, "b-host", item, "files", "plan.txt"), "w") as f:
            f.write("changed on the way\n")
        r = self.peer(self.b, "collect", "--all")
        self.assertIn("did not match its sha256 list", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.b, "Downloads", "from-a-host", "plan.txt")))
        self.assertEqual(self.waiting("b-host"), [item])
        self.assertEqual(len([t for t in self.inbox(self.b) if "did not match" in t]), 1)
        self.peer(self.b, "collect", "--all")
        self.assertEqual(len([t for t in self.inbox(self.b) if "did not match" in t]), 1)

    def test_secrets_and_what_stays_home_are_refused(self):
        cases = [self.make("old_backup_code.txt", "1234 5678\n"),
                 self.make("plain.txt", "-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n"),
                 self.make("site/.env", "X=1\n")]
        st = os.path.join(self.a, ".local", "share", "agentic", "threads")
        os.makedirs(st)
        with open(os.path.join(st, "t.md"), "w") as f:
            f.write("state\n")
        cases.append(st)
        os.makedirs(os.path.join(self.a, "Downloads", "linked"))
        os.symlink("/etc/hostname", os.path.join(self.a, "Downloads", "linked", "h"))
        cases.append(os.path.join(self.a, "Downloads", "linked"))
        for c in cases:
            r = self.peer(self.a, "put", "b-host", c, mode="down")
            self.assertIn(r.returncode, (1, 3), (c, r.stderr))
            self.assertIn("nothing sent", r.stderr, c)
        self.assertEqual(self.waiting("b-host"), [])

    def test_straight_to_an_awake_machine(self):
        self.make("photo.jpg", "jpeg bytes")
        r = self.peer(self.a, "put", "b-host", os.path.join(self.a, "Downloads", "photo.jpg"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("b-host has it: photo.jpg from a-host: 1 file(s)", r.stdout)
        with open(os.path.join(self.b, "Downloads", "from-a-host", "photo.jpg")) as f:
            self.assertEqual(f.read(), "jpeg bytes")
        self.assertEqual(self.waiting("b-host"), [])
        self.assertEqual(os.listdir(os.path.join(self.b, "state", "peer", "incoming")), [])

    def test_kept_here_while_the_hub_is_away_then_moved_there(self):
        r = self.peer(self.a, "send", "b-host", "later", mode="down", PEER_HUB_DIR="/proc/no-hub")
        self.assertEqual(r.returncode, 75, r.stderr)
        self.assertEqual(len(os.listdir(os.path.join(self.a, "state", "peer", "outbox", "b-host"))), 1)
        self.peer(self.a, "collect", "--all", mode="down")
        self.assertEqual(os.listdir(os.path.join(self.a, "state", "peer", "outbox", "b-host")), [])
        self.peer(self.b, "collect", "--all")
        self.assertEqual(self.inbox(self.b), ["later"])

    def test_a_file_that_cannot_be_moved_stays_on_the_hub(self):
        src = self.make("f.txt", "precious\n")
        self.assertEqual(self.peer(self.a, "put", "b-host", src, mode="down").returncode, 0)
        d = os.path.join(self.b, "Downloads", "from-a-host")
        os.makedirs(d)
        os.chmod(d, 0o500)                                  # stands for a full disk or a name too long
        try:
            r = self.peer(self.b, "collect", "--all")
        finally:
            os.chmod(d, 0o700)
        self.assertNotIn("sha256 ok", r.stdout)
        self.assertEqual((self.inbox(self.b), len(self.waiting("b-host"))), ([], 1))
        self.peer(self.b, "collect", "--all")
        self.assertEqual((os.listdir(d), self.waiting("b-host")), (["f.txt"], []))

    def test_a_host_that_does_not_collect_holds_up_no_other(self):
        for host in ("a-typo", "b-host"):
            box = os.path.join(self.a, "state", "peer", "outbox", host)
            os.makedirs(box)
            with open(os.path.join(box, "a-host-1797538204000000001"), "w") as f:
                f.write("for " + host)
        self.peer(self.a, "collect", "--all", mode="down")
        self.assertEqual(len(self.waiting("b-host")), 1)
        self.assertEqual(len(os.listdir(os.path.join(self.a, "state", "peer", "outbox", "a-typo"))), 1)

    def test_two_collects_at_once_take_a_file_once(self):
        self.peer(self.a, "put", "b-host", self.make("f.txt", "x\n"), mode="down")
        slow = os.path.join(self.dir, "slow")
        os.makedirs(slow)
        with open(os.path.join(slow, "sha256sum"), "w") as f:        # a second collect runs while the first checks
            f.write('#!/bin/sh\nif [ "$1" = -c ] && mkdir "%s/once" 2>/dev/null; then '
                    '"%s/.local/bin/peer" collect --all </dev/null >&2; fi\nexec %s "$@"\n'
                    % (slow, self.b, shutil.which("sha256sum")))
        os.chmod(os.path.join(slow, "sha256sum"), 0o755)
        self.peer(self.b, "collect", "--all", PATH=slow + os.pathsep + self.env[self.b]["PATH"])
        self.assertTrue(os.path.isdir(os.path.join(slow, "once")))
        got = self.inbox(self.b)
        self.assertEqual(len(got), 1, got)
        self.assertIn("sha256 ok", got[0])


if __name__ == "__main__":
    unittest.main()
