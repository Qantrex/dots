#!/usr/bin/env python3
"""install/links.sh lists every file of every package: a package that is missing there is never linked, and a file
that is missing is never checked by verify-dotfiles.sh.

Run: python3 tests/test_links.py
"""
import os
import subprocess
import unittest

REPO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


class LinksTest(unittest.TestCase):
    def test_every_package_file_is_under_a_link_and_every_link_has_a_file(self):
        out = subprocess.run(["bash", "-c", '. install/links.sh; printf "%s\\n" "${LINKS[@]}"'], cwd=REPO,
                             capture_output=True, text=True, check=True).stdout.split("\n")
        links = [f"{pkg}/{path}" for path, pkg in (l.split("|") for l in out if l)]
        self.assertEqual(len(links), len(set(links)))
        files = subprocess.run(["git", "ls-files", "-z", "--", "*/.*"], cwd=REPO, capture_output=True, text=True,
                               check=True).stdout.split("\0")
        files = [f for f in files if f and os.path.lexists(os.path.join(REPO, f))]
        self.assertGreater(len(files), 100)
        under = lambda f, l: f == l or f.startswith(l + "/")
        self.assertEqual([f for f in files if not any(under(f, l) for l in links)], [])
        self.assertEqual([l for l in links if not any(under(f, l) for f in files)], [])


if __name__ == "__main__":
    unittest.main()
