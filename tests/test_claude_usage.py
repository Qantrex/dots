#!/usr/bin/env python3
"""claude-usage: the other machines' spending in the calibration, the meter's own movement, old rates dropped."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from importlib.machinery import SourceFileLoader

HERE = os.path.dirname(os.path.abspath(__file__))
CU = os.path.join(HERE, "..", "bin", ".local", "bin", "claude-usage")
T0 = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc).timestamp()
RESET = T0 + 3 * 86400                     # the weekly window runs from T0 - 4 days to T0 + 3 days


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")


def request(t, rid):
    """One Opus request of 1M input tokens: $4.00."""
    return {"type": "assistant", "timestamp": iso(t), "requestId": rid,
            "message": {"id": rid, "model": "claude-opus-5-5", "usage": {"input_tokens": 1_000_000,
                                                                         "output_tokens": 0}}}


class Env:
    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="claude-usage-test-")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTIC_", "CLAUDE", "XDG_"))}
        self.env.update(HOME=self.dir, USAGE_HOMELAB_BIN=os.path.join(self.dir, "no-homelab-agent"),
                        USAGE_PEER_BIN=os.path.join(self.dir, "peer"))
        self.cache = os.path.join(self.dir, ".cache", "agentic")
        os.makedirs(self.cache)
        os.makedirs(os.path.join(self.dir, ".config", "peer"))
        os.makedirs(os.path.join(self.dir, ".local", "state", "agentic"))
        os.makedirs(os.path.join(self.dir, ".claude", "projects", "-tmp-x"))

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def meter(self, readings):
        with open(os.path.join(self.dir, ".local", "state", "agentic", "usage.log"), "w") as f:
            for t, week, reset in readings:
                f.write(f"{int(t)} 1 {int(t) + 3600} {week} {int(reset)}\n")

    def requests(self, times):
        path = os.path.join(self.dir, ".claude", "projects", "-tmp-x", "s1.jsonl")
        with open(path, "w") as f:
            for i, t in enumerate(times):
                f.write(json.dumps(request(t, f"r{i}")) + "\n")
        os.utime(path, (T0 + 86400, T0 + 86400))

    def peer(self, buckets=None, fail=False):
        """The other machine: one host in peer's collect file, and a `peer usage` stub."""
        with open(os.path.join(self.dir, ".config", "peer", "collect"), "w") as f:
            f.write("# hosts\nother-box here\n")
        stub = os.path.join(self.dir, "peer")
        with open(stub, "w") as f:
            if fail:
                f.write("#!/bin/sh\necho 'peer: other-box unreachable' >&2\nexit 75\n")
            else:
                f.write("#!/bin/sh\n[ \"$1 $2\" = \"usage other-box\" ] || exit 2\n"
                        f"echo '{json.dumps({'generated': 0, 'buckets': buckets or {}})}'\n")
        os.chmod(stub, 0o755)

    def peers_cache(self, data=None):
        path = os.path.join(self.cache, "claude-usage-peers.json")
        if data is not None:
            with open(path, "w") as f:
                json.dump(data, f)
        with open(path) as f:
            return json.load(f)

    def calibration(self, data=None):
        path = os.path.join(self.cache, "claude-usage-calibration.json")
        if data is not None:
            with open(path, "w") as f:
                json.dump(data, f)
        with open(path) as f:
            return json.load(f)

    def run(self, *args):
        r = subprocess.run([sys.executable, CU, *args], capture_output=True, text=True, env=self.env)
        if r.returncode:
            raise AssertionError(f"claude-usage {' '.join(args)} failed: {r.stderr}")
        return r.stdout

    def module(self):
        """claude-usage loaded in this process with this home (its paths are read at import)."""
        old = dict(os.environ)
        os.environ.clear()
        os.environ.update(self.env)
        try:
            return SourceFileLoader(f"cu{time.time_ns()}", CU).load_module()
        finally:
            os.environ.clear()
            os.environ.update(old)


class CalibrateTest(unittest.TestCase):
    def setUp(self):
        self.e = Env()
        self.e.meter([(T0 - 600, 2, RESET), (T0 + 3600, 10, RESET), (T0 + 7200, 20, RESET)])
        self.e.requests([T0 - 1800, T0 + 1800, T0 + 5400])       # $4 each

    def tearDown(self):
        self.e.close()

    def test_the_other_machines_spending_is_added(self):
        self.e.peer({str(int(T0)): 28.0})
        out = self.e.run("calibrate")
        self.assertIn("other-box: spending known up to", out)
        self.assertEqual(self.e.calibration()["week"], (12 + 28) / 20)      # all three requests and the PC's $28
        self.assertIn("of which other machines $28.00", out)

    def test_it_measures_only_up_to_the_last_answer(self):
        """A machine that answered at T0 + 1 h, then went off: the meter is read at that time, not later."""
        self.e.peer(fail=True)
        self.e.peers_cache({"other-box": {"fetched": T0 + 3650, "tried": time.time(),
                                          "buckets": {str(int(T0)): 28.0, str(int(T0 + 3600 + 600)): 99.0}}})
        self.e.run("calibrate")
        self.assertEqual(self.e.calibration()["week"], (8 + 28) / 10)       # two requests by T0 + 1 h, meter 10

    def test_a_machine_that_never_answered_keeps_the_last_good_value_and_old_rates_are_dropped(self):
        self.e.peer(fail=True)
        self.e.calibration({"week": 3.59, "5h": 0.5, "checked": time.time()})   # from before 2026-12-15
        out = self.e.run("calibrate")
        self.assertIn("never answered", out)
        self.assertIn("fallback $13.00", out)
        self.assertNotIn("week", self.e.calibration())
        self.assertEqual(self.e.peers_cache()["other-box"]["error"], "peer: other-box unreachable")
        self.e.calibration({"v": 2, "week": 12.5, "checked": time.time()})
        self.assertEqual(self.e.module().per_percent(), 12.5)

    def test_an_old_measurement_is_renewed_in_the_background(self):
        """`thread progress` asks for it inside a hook with a time limit: it gets the last value at once."""
        self.e.peer({str(int(T0)): 28.0})
        self.e.run("fetch")
        slow = os.path.join(self.e.dir, "slow")
        with open(slow, "w") as f:                      # one part of the measurement that takes long
            f.write(f"#!/bin/sh\necho x >> {self.e.dir}/measured\nsleep 3\nexit 1\n")
        os.chmod(slow, 0o755)
        self.e.env["USAGE_HOMELAB_BIN"] = slow
        self.e.calibration({"v": 2, "week": 12.5, "checked": time.time() - 3600})
        ask = [sys.executable, "-c", "import sys; from importlib.machinery import SourceFileLoader as L; "
               f"m = L('cu', {CU!r}).load_module(); print(m.per_percent(), m.per_percent())"]
        t = time.time()
        runs = [subprocess.Popen(ask, stdout=subprocess.PIPE, text=True, env=self.e.env) for _ in range(3)]
        self.assertEqual([r.communicate()[0] for r in runs], ["12.5 12.5\n"] * 3)
        self.assertLess(time.time() - t, 2.5)
        while self.e.calibration()["week"] == 12.5 and time.time() - t < 20:
            time.sleep(0.2)
        self.assertEqual(self.e.calibration()["week"], 2.0)             # (12 + 28) / 20
        with open(os.path.join(self.e.dir, "measured")) as f:
            self.assertEqual(len(f.readlines()), 1)                     # three asked at once, one measured

    def test_fetch_keeps_older_buckets_and_asks_at_most_every_15_minutes(self):
        old = str(int(time.time() - 20 * 86400))
        self.e.peers_cache({"other-box": {"fetched": time.time() - 3600, "buckets": {old: 5.0}}})
        self.e.peer({str(int(time.time() - 600)): 7.0})
        self.e.run("fetch")
        b = self.e.peers_cache()["other-box"]["buckets"]
        self.assertEqual(sorted(b.values()), [5.0, 7.0])
        self.e.peer({str(int(time.time() - 600)): 9.0})
        self.e.run("fetch")                                                 # 15 minutes not over: not asked
        self.assertNotIn(9.0, self.e.peers_cache()["other-box"]["buckets"].values())
        self.e.run("fetch", "--force")
        self.assertIn(9.0, self.e.peers_cache()["other-box"]["buckets"].values())

    def test_dollars_gives_this_machines_own_spending_in_buckets(self):
        d = json.loads(self.e.run("dollars", "--since", str(int(T0))))
        self.assertEqual(sum(d["buckets"].values()), 8.0)                  # the two requests after T0


class MeterTest(unittest.TestCase):
    def test_the_meter_moves_across_a_reset_and_ignores_stale_readings(self):
        e = Env()
        try:
            new = T0 + 7 * 86400                                      # the old window ends at T0
            e.meter([(T0 - 7200, 11, T0), (T0 - 3600, 50, T0), (T0 - 60, 77, T0),
                     (T0 + 120, 70, T0),                                    # a stale session after the reset
                     (T0 + 600, 1, new), (T0 + 4000, 6, new), (T0 + 4100, 4, new)])
            cu = e.module()
            self.assertEqual(cu.meter_points(T0 - 5000, T0 + 5000), (77 - 11) + 6)
            self.assertEqual(cu.meter_points(T0 + 300, T0 + 5000), 6 - 1)  # no reading before: its lowest
        finally:
            e.close()

    def test_old_readings_in_the_log_never_replace_the_newer_one(self):
        """The log lines of 2026-12-26 from before the status line sorted them out: (5h, week)."""
        cu = Env()
        self.addCleanup(cu.close)
        rows = [(T0 + i, five, T0 + 3600, week, RESET) for i, (five, week) in enumerate(
            ((13, 41), (51, 46), (60, 47), (51, 46), (60, 47), (13, 41), (60, 47), (59, 48), (13, 41)))]
        self.assertEqual([(r[1], r[3]) for r in cu.module().in_force(rows)],
                         [(13, 41), (51, 46)] + [(60, 47)] * 5 + [(60, 48)] * 2)

    def test_a_reset_used_within_the_week_starts_the_count_again(self):
        """2026-12-24: 99 % of the week, then 0 % with the same weekly reset, while old sessions still say 99."""
        e = Env()
        self.addCleanup(e.close)
        used = T0 + 7200
        with open(os.path.join(e.dir, ".local", "state", "agentic", "usage.log"), "w") as f:
            for t, five, five_at, week in ((T0, 90, T0 + 9000, 90), (T0 + 3600, 100, T0 + 9000, 99),
                                           (used, 0, T0 + 20000, 0), (used + 5, 100, T0 + 9000, 99),
                                           (used + 60, 3, T0 + 20000, 0), (used + 3600, 40, T0 + 20000, 10)):
                f.write(f"{int(t)} {five} {int(five_at)} {week} {int(RESET)}\n")
        cu = e.module()
        self.assertEqual(cu.window_reading(cu.read_log(), 3, 4, 7 * 86400), (used, 10, 10, used + 3600))
        self.assertEqual(cu.meter_points(T0 + 60, used + 7200), 9 + 10)
        e.requests([T0 + 1800, used + 600, used + 1200])                    # $4 before the reset, $8 after
        e.run("calibrate")
        self.assertEqual(e.calibration()["week"], 8 / 10)
        self.assertEqual(e.calibration()["5h"], 8 / 40)                     # not what was spent just before it

    def test_a_late_answer_at_a_window_change_is_no_reset(self):
        e = Env()
        self.addCleanup(e.close)
        with open(os.path.join(e.dir, ".local", "state", "agentic", "usage.log"), "w") as f:
            for i, (five_at, week) in enumerate(((T0 + 3600, 30), (T0 + 3600, 40), (T0 + 21600, 39),
                                                 (T0 + 21600, 40), (T0 + 21600, 42))):
                f.write(f"{int(T0 + i * 1800)} 9 {int(five_at)} {week} {int(RESET)}\n")
        cu = e.module()
        self.assertEqual(cu.window_reading(cu.read_log(), 3, 4, 7 * 86400), (RESET - 7 * 86400, 42, 42, T0 + 7200))
        self.assertEqual(cu.meter_points(T0 + 60, T0 + 9000), 12)


class DamagedLogTest(unittest.TestCase):
    def test_zero_bytes_from_a_power_off_do_not_stop_the_reading(self):
        cu = SourceFileLoader("cu_damaged", CU).load_module()
        with tempfile.TemporaryDirectory() as d:
            cu.LOG = os.path.join(d, "usage.log")
            with open(cu.LOG, "wb") as f:
                f.write(b"1000 1 9000 10 90000\n" + b"\0" * 90 + b"2000 2 9000 11 90000\n"
                        + b"x 2 9000 11 90000\n" + b"3000 3 9000 12 90000\n")
            self.assertEqual([r[0] for r in cu.read_log()], [1000.0, 2000.0, 3000.0])


if __name__ == "__main__":
    unittest.main()
