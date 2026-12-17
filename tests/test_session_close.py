#!/usr/bin/env python3
"""Tests for bin/.local/bin/session-close. The watcher runs against a private D-Bus with a fake logind (it hands out
a pipe as the inhibitor lock and emits PrepareForShutdown on SIGUSR1 = true, SIGUSR2 = false) and a systemctl stub
that logs its calls, so no real unit is stopped and nothing shuts down.

Run: python3 tests/test_session_close.py
"""
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", ".local", "bin", "session-close")

FAKE_LOGIND = r'''
import os, sys, signal
import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib
log = open(sys.argv[2], "a", buffering=1)
bus = Gio.DBusConnection.new_for_address_sync(sys.argv[1], Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                                              Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
xml = """<node><interface name="org.freedesktop.login1.Manager">
<method name="Inhibit"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/>
<arg type="s" direction="in"/><arg type="h" direction="out"/></method>
<signal name="PrepareForShutdown"><arg type="b"/></signal></interface></node>"""
iface = Gio.DBusNodeInfo.new_for_xml(xml).interfaces[0]
def watch_lock(r):
    def gone(fd, _cond):
        if not os.read(fd, 1):
            log.write("lock released\n"); os.close(fd); return False
        return True
    GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, r, GLib.IOCondition.IN | GLib.IOCondition.HUP, gone)
def call(conn, sender, path, iface_name, method, params, inv):
    what, who, why, mode = params.unpack()
    r, w = os.pipe()
    log.write(f"inhibit {what} {who} {mode}\n")
    fds = Gio.UnixFDList.new(); fds.append(w); os.close(w)
    watch_lock(r)
    inv.return_value_with_unix_fd_list(GLib.Variant("(h)", (0,)), fds)
bus.register_object("/org/freedesktop/login1", iface, call, None, None)
def emit(value):
    bus.emit_signal(None, "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "PrepareForShutdown",
                    GLib.Variant("(b)", (value,)))
    log.write(f"emitted {value}\n")
    return GLib.SOURCE_CONTINUE
GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, emit, True)
GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR2, emit, False)
Gio.bus_own_name_on_connection(bus, "org.freedesktop.login1", Gio.BusNameOwnerFlags.NONE,
                               lambda *a: log.write("ready\n"), None)
GLib.MainLoop().run()
'''


class SessionClose(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="session-close-test-")
        self.bin = os.path.join(self.dir, "stubbin")
        os.makedirs(self.bin)
        self.calls = os.path.join(self.dir, "calls")
        self.events = os.path.join(self.dir, "events")
        open(self.calls, "w").close()
        open(self.events, "w").close()
        # ConsistsOf: three units, the portal not running; stop sleeps when STOP_SLOW exists
        with open(os.path.join(self.bin, "systemctl"), "w") as f:
            f.write(f'''#!/bin/sh
echo "$*" >> {self.calls}
case "$*" in
  *"-p ConsistsOf"*) echo "hyprpolkitagent.service xdg-desktop-portal-gtk.service vault-sync.service" ;;
  *is-active*) printf 'active\\ninactive\\nactive\\n' ;;
  *"stop graphical-session.target"*) [ -e {self.dir}/STOP_SLOW ] && sleep 30 ;;
esac
exit 0
''')
        os.chmod(os.path.join(self.bin, "systemctl"), 0o755)
        self.dbus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address=1"],
                                     stdout=subprocess.PIPE, text=True)
        self.addr = self.dbus.stdout.readline().strip()
        self.env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"], SESSION_CLOSE_BUS=self.addr)
        fake = os.path.join(self.dir, "fake_logind.py")
        with open(fake, "w") as f:
            f.write(FAKE_LOGIND)
        self.logind = subprocess.Popen([sys.executable, "-W", "ignore", fake, self.addr, self.events])
        self.wait_for(lambda: "ready" in self.read(self.events))
        self.watcher = None

    def tearDown(self):
        for p in (self.watcher, self.logind, self.dbus):
            if p and p.poll() is None:
                p.kill()
                p.wait()
        shutil.rmtree(self.dir, ignore_errors=True)

    @staticmethod
    def read(path):
        with open(path) as f:
            return f.read()

    def wait_for(self, cond, secs=8):
        end = time.time() + secs
        while time.time() < end:
            if cond():
                return
            time.sleep(0.05)
        self.fail(f"timed out; events: {self.read(self.events)!r} calls: {self.read(self.calls)!r}")

    def start(self):
        self.watcher = subprocess.Popen([sys.executable, TOOL, "watch"], env=self.env, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, text=True)
        self.wait_for(lambda: "inhibit shutdown session-close delay" in self.read(self.events))

    def shutdown(self, value=True):
        self.logind.send_signal(signal.SIGUSR1 if value else signal.SIGUSR2)

    def test_it_takes_a_delay_lock_and_holds_it(self):
        self.start()
        time.sleep(0.5)
        self.assertNotIn("lock released", self.read(self.events))
        self.assertEqual(self.read(self.calls), "")

    def test_a_shutdown_stops_the_session_first_then_releases_the_lock(self):
        self.start()
        self.shutdown()
        self.wait_for(lambda: "lock released" in self.read(self.events))
        calls = self.read(self.calls).splitlines()
        self.assertIn("--user stop graphical-session.target", calls)   # the stop returned before the release
        self.assertEqual(self.read(self.events).count("inhibit"), 1)
        self.assertIsNone(self.watcher.poll())                    # keeps running for a cancel

    def test_a_cancelled_shutdown_starts_the_running_units_again_and_locks_again(self):
        self.start()
        self.shutdown()
        self.wait_for(lambda: "lock released" in self.read(self.events))
        self.shutdown(False)
        self.wait_for(lambda: self.read(self.events).count("inhibit") == 2)
        self.assertIn("--user start hyprland-session.target hyprpolkitagent.service vault-sync.service",
                      self.read(self.calls).splitlines())

    def test_a_stop_that_hangs_is_cut_off_so_the_shutdown_goes_on(self):
        open(os.path.join(self.dir, "STOP_SLOW"), "w").close()
        self.start()
        t = time.time()
        self.shutdown()
        self.wait_for(lambda: "lock released" in self.read(self.events), secs=10)
        self.assertLess(time.time() - t, 6)                       # logind waits 5 s at most anyway

    def test_close_alone_stops_the_target(self):
        r = subprocess.run([sys.executable, TOOL, "close"], env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--user stop graphical-session.target", self.read(self.calls))
        self.assertIn("stopped graphical-session.target (2 units)", r.stdout)


if __name__ == "__main__":
    unittest.main()
