#!/usr/bin/env python3
"""Proves what bin/.local/bin/dubious promises, by trying each thing from inside its sandbox.

Run: python3 tests/test_dubious.py   (needs Hyprland, the tailnet up, the internet; opens on the hidden workspace)

The same attempts also run outside the sandbox and have to succeed there: a "blocked" only counts when the thing is
really there to reach. Uses harmless addresses only.
"""
import importlib.machinery
import importlib.util
import ipaddress
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

PATH = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "bin", ".local", "bin", "dubious")
loader = importlib.machinery.SourceFileLoader("dubious", PATH)
dubious = importlib.util.module_from_spec(importlib.util.spec_from_loader("dubious", loader))
sys.dont_write_bytecode = True
loader.exec_module(dubious)
RUN = os.environ.get("XDG_RUNTIME_DIR", "")

# Runs inside and outside: argv[1] is the list of things to try, the answers go to stdout as JSON.
PROBE = r'''
import ctypes, json, os, socket, struct, sys, time
want, got = json.loads(sys.argv[1]), {}

def attempt(f, *a):
    try: return f(*a)
    except Exception as e: return False

def unix(path):
    s = socket.socket(socket.AF_UNIX); s.settimeout(3); s.connect(path.replace("@", "\0", 1)); return True

def tcp(host, port):
    socket.create_connection((host, port), 4).close(); return True

def socks(host, port, command=1):
    s = socket.socket(socket.AF_UNIX); s.settimeout(45); s.connect("/run/net")
    s.sendall(b"\5\1\0"); s.recv(2)
    s.sendall(bytes([5, command, 0, 3, len(host)]) + host.encode() + struct.pack("!H", port))
    return s.recv(10)[1]

for p in want["read"]: got["read " + p] = attempt(lambda: bool(os.listdir(p) if os.path.isdir(p) else open(p, "rb").read(1)))
for p in want["unix"]: got["unix " + p] = attempt(unix, p)
for h, p in want["tcp"]: got[f"tcp {h} {p}"] = attempt(tcp, h, p)
got["dns"] = attempt(lambda: bool(socket.getaddrinfo("example.com", 443)))
got["interfaces"] = [n for _, n in socket.if_nameindex()]
got["processes"] = len([p for p in os.listdir("/proc") if p.isdigit()])
if os.path.exists("/run/net"):
    for h, p in want["socks"]: got[f"socks {h} {p}"] = attempt(socks, h, p)
    got["socks bind"], got["socks udp"] = socks("example.com", 443, 2), socks("example.com", 443, 3)
    got["write"] = [p for p in ("/usr", "/etc/fonts", "/run/dubious") if attempt(lambda: open(p + "/x" if os.path.isdir(p) else p, "w")) is not False]
    os.makedirs("Downloads"); open("Downloads/" + want["canary"], "w").write("x")
    X = ctypes.CDLL("libX11.so.6"); X.XOpenDisplay.restype = ctypes.c_void_p
    X.XDefaultRootWindow.restype = X.XGetSelectionOwner.restype = X.XInternAtom.restype = ctypes.c_ulong
    X.XCreateSimpleWindow.restype = ctypes.c_ulong
    d = ctypes.c_void_p(X.XOpenDisplay(None)); L = ctypes.c_ulong
    clip = [L(X.XInternAtom(d, n, 0)) for n in (b"CLIPBOARD", b"PRIMARY")]
    got["clipboard inside"] = [X.XGetSelectionOwner(d, c) for c in clip]
    w = L(X.XCreateSimpleWindow(d, L(X.XDefaultRootWindow(d)), 0, 0, 9, 9, 0, L(0), L(0)))
    for c in clip: X.XSetSelectionOwner(d, c, w, L(0))
    X.XSync(d, 0); got["copied inside"] = all(X.XGetSelectionOwner(d, c) == w.value for c in clip)
    time.sleep(1.5)
print(json.dumps(got))
'''


def listener(family, address):
    s = socket.socket(family)
    s.bind((address, 0))
    s.listen()
    threading.Thread(target=lambda: [s.accept()[0].close() for _ in iter(int, 1)], daemon=True).start()
    return [address, s.getsockname()[1]]


def windows():
    return json.loads(subprocess.run(["hyprctl", "clients", "-j"], capture_output=True).stdout)


class Sealed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        links = json.loads(subprocess.run(["ip", "-j", "addr"], capture_output=True).stdout)
        cls.mine = [a["local"] for l in links for a in l.get("addr_info", [])
                    if a["scope"] == "global" and l["operstate"] != "DOWN"]
        cls.local = [listener(socket.AF_INET6 if ":" in a else socket.AF_INET, a) for a in ["127.0.0.1", "::1", *cls.mine]]
        route = json.loads(subprocess.run(["ip", "-j", "route", "show", "default"], capture_output=True).stdout)
        cls.router = route[0]["gateway"]
        port = cls.local[0][1]
        home = os.path.expanduser("~")
        cls.read = [p for p in (home, home + "/.ssh", home + "/.config", home + "/.config/mozilla", home + "/.mozilla", RUN,
                                "/etc/passwd", "/etc/machine-id", "/var/lib", "/sys/class", "/dev/input", "/dev/dri")
                    if os.path.exists(p)]
        cls.unix = [p for p in (RUN + "/bus", RUN + "/" + os.environ["WAYLAND_DISPLAY"], RUN + "/keyring/control",
                                os.environ.get("SSH_AUTH_SOCK", ""), "/run/dbus/system_bus_socket", RUN + "/pipewire-0",
                                "/tmp/.X11-unix/X0", "@/tmp/.X11-unix/X0", "/run/docker.sock",
                                "/run/tailscale/tailscaled.sock") if p and (p[0] == "@" or os.path.exists(p))]
        cls.refused = [*cls.local, [cls.router, 80], [cls.router, 53], ["100.100.100.100", 53], ["localhost", port],
                       [socket.gethostname(), port], ["127.0.0.1.nip.io", port], ["::ffff:127.0.0.1", port],
                       ["2130706433", port], ["127.1", port], ["0.0.0.0", port], ["64:ff9b::7f00:1", port]]
        cls.before = cls.leftovers()    # other windows of it may be open
        cls.canary = "dubious-canary-" + os.urandom(4).hex()
        want = json.dumps({"read": cls.read, "unix": cls.unix, "tcp": [*cls.local, [cls.router, 80], [cls.router, 53], ["100.100.100.100", 53], ["1.1.1.1", 443]],
                           "socks": [*cls.refused, ["example.com", 443], ["1.1.1.1", 443], ["no-such-name.invalid", 80]],
                           "canary": cls.canary})
        out = subprocess.run([sys.executable, "-I", "-c", PROBE, want], capture_output=True, text=True)
        cls.outside = json.loads(out.stdout)
        cls.history = subprocess.run(["cliphist", "list"], capture_output=True).stdout.splitlines()[:1]
        with tempfile.TemporaryDirectory() as d:
            with open(d + "/log", "w+") as log, open(d + "/x", "w+") as xlog:
                dubious.run(["python3", "-I", "-c", PROBE, want], "", log, xlog, dict(os.environ, WAYLAND_DEBUG="client"))
                log.seek(0), xlog.seek(0)
                text, cls.wayland = log.read(), xlog.read()
        try:
            cls.inside = json.loads(text.splitlines()[-1])
        except (IndexError, ValueError):
            raise AssertionError("the probe did not finish inside: " + text[-2000:])

    @staticmethod
    def leftovers():
        return sorted(n for n in os.listdir(RUN) if n.startswith("dubious-"))

    def blocked(self, kind, least):
        keys = [k for k in self.inside if k.startswith(kind + " ")]
        there = [k for k in keys if self.outside[k]]
        self.assertGreaterEqual(len(there), least, f"too little to reach outside, this proves nothing: {self.outside}")
        for k in keys:
            with self.subTest(k):
                self.assertFalse(self.inside[k])

    def test_no_files(self):
        self.blocked("read", 6)
        self.assertEqual(self.inside["write"], [])
        self.assertLess(self.inside["processes"], 5)

    def test_no_session_sockets(self):
        self.blocked("unix", 5)

    def test_no_direct_network(self):
        self.blocked("tcp", 4)
        self.assertTrue(self.outside["dns"])
        self.assertFalse(self.inside["dns"])
        self.assertEqual(self.inside["interfaces"], ["lo"])

    def test_filter_lets_only_the_internet_through(self):
        self.assertEqual(self.inside["socks example.com 443"], 0)
        self.assertEqual(self.inside["socks 1.1.1.1 443"], 0)
        nothing = self.inside["socks no-such-name.invalid 80"]
        self.assertEqual(nothing, 4)
        for h, p in self.refused:
            with self.subTest(h):   # the same answer as for a name that does not exist
                self.assertEqual(self.inside[f"socks {h} {p}"], nothing)
        self.assertEqual([self.inside["socks bind"], self.inside["socks udp"]], [4, 4])

    def test_filter_addresses(self):
        f = dubious.Filter()
        f.own()
        for a in ("10.0.0.1", "172.16.0.1", "192.168.1.1", "100.64.0.1", "169.254.169.254", "224.0.0.1", "ff02::1", "fe80::1",
                  "fd00::1", "::1", "::ffff:192.168.0.1", "::7f00:1", "64:ff9b::c0a8:1", "2002:c0a8:1::1", "255.255.255.255"):
            with self.subTest(a):
                self.assertFalse(f.allowed(a))
        self.assertTrue(f.allowed("1.1.1.1") and f.allowed("2606:4700:4700::1111"))
        f.ours.append(ipaddress.ip_network("1.1.1.1/32"))    # e.g. the router's public address
        self.assertFalse(f.allowed("1.1.1.1"))

    def test_warns_but_blocks_no_content(self):
        told = []
        f = dubious.Filter("https://malware.testcategory.com/x")    # Cloudflare's test names, harmless pages
        f.warn = told.append
        for n in ("example.com", "nudity.testcategory.com", "malware.testcategory.com", "phishing.testcategory.com"):
            self.assertTrue(any(f.allowed(a) for a in f.lookup(n)), n)
        end = time.time() + 10
        while len(told) < 2 and time.time() < end:
            time.sleep(0.1)
        time.sleep(0.5)
        self.assertEqual(sorted(told), ["This page leads to a site that is", "This site is"])

    def test_the_real_command(self):
        """the whole way through systemd-run: the window the border rule looks for, and no trace of the link"""
        name = "canary-" + os.urandom(4).hex() + ".example.com"
        old = {c["address"] for c in windows()}
        p = subprocess.Popen([PATH, f"https://{name}/"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        new, end = [], time.time() + 10
        while not new and time.time() < end:
            time.sleep(0.2)
            new = [c for c in windows() if c["address"] not in old]
        time.sleep(3)
        processes = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout
        p.terminate()
        p.wait(15)
        self.assertEqual([(c["class"], c["title"]) for c in new], [("org.freedesktop.Xwayland", "Xwayland on :66")])
        self.assertIn("/run/dubious", processes)
        self.assertNotIn(name, processes)
        journal = subprocess.run(["journalctl", "--user", "--since", "-2min", "-o", "cat"], capture_output=True, text=True).stdout
        self.assertIn("Dubious links", journal)
        self.assertNotIn(name, journal)

    def test_clipboard_is_apart(self):
        self.assertEqual(self.inside["clipboard inside"], [0, 0])
        self.assertTrue(self.inside["copied inside"])
        # the nested screen never asks Hyprland for a clipboard at all, so there is no way across in either direction
        binds = [l for l in self.wayland.splitlines() if ".bind(" in l]
        self.assertTrue(any("wl_compositor" in l for l in binds), "no Wayland log, this proves nothing")
        self.assertIn("data_control", self.wayland)     # it was on offer
        for l in binds:
            self.assertNotRegex(l, "data_device|data_control|primary_selection|screencopy|virtual_keyboard")
        self.assertEqual(subprocess.run(["cliphist", "list"], capture_output=True).stdout.splitlines()[:1], self.history)

    def test_nothing_is_left(self):
        self.assertEqual(self.leftovers(), self.before)
        self.assertFalse(os.path.exists(dubious.HOME))
        for d in (os.path.expanduser("~/Downloads"), os.path.expanduser("~"), "/tmp"):
            self.assertFalse(os.path.exists(os.path.join(d, self.canary)))

    def test_links(self):
        self.assertEqual(dubious.clean(" https://example.com/a?b=c\n"), "https://example.com/a?b=c")
        self.assertEqual(dubious.clean("example.com/x"), "https://example.com/x")
        for bad in ("", "--help", "file:///etc/passwd", "javascript:alert(1)", "about:config", "two words", "a.b -P x", "https://"):
            with self.subTest(bad):
                self.assertIsNone(dubious.clean(bad))

    def test_never_the_default_browser(self):
        d = os.path.join(os.path.dirname(PATH), "..", "..", "..", "desktop-entries", ".local", "share", "applications")
        for n in ("dubious.desktop", "dubious-clip.desktop"):
            with open(os.path.join(d, n)) as f:
                self.assertNotIn("MimeType", f.read())


if __name__ == "__main__":
    if "DUBIOUS_TEST" in os.environ or "WAYLAND_DISPLAY" not in os.environ or not shutil.which("hyprctl"):
        unittest.main()
    with tempfile.TemporaryDirectory() as d:     # again as a child of Hyprland, so the window opens out of sight
        with open(d + "/run", "w") as f:
            f.write(f"#!/bin/sh\nDUBIOUS_TEST=1 '{sys.executable}' -B '{os.path.realpath(__file__)}' -v >{d}/log 2>&1\necho $? >{d}/code\n")
        subprocess.run(["hyprctl", "dispatch", f'hl.dsp.exec_cmd("sh {d}/run", {{ workspace = "name:agent silent" }})'],
                       capture_output=True, check=True)
        end = time.time() + 180
        while not os.path.exists(d + "/code") and time.time() < end:
            time.sleep(0.3)
        time.sleep(0.2)
        print(open(d + "/log").read() if os.path.exists(d + "/log") else "it did not start")
        sys.exit(int(open(d + "/code").read()) if os.path.exists(d + "/code") else 1)
