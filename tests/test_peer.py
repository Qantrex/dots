"""peer send: long messages arrive whole, and nothing is ever cut without the sender being told. A stub ssh runs
the remote command locally in a throwaway HOME, with the real inbox (or an old one) in its ~/.local/bin."""
import json
import os
import shutil
import subprocess
import tempfile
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


if __name__ == "__main__":
    unittest.main()
