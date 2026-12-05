"""Offline tests for scripts/adguard_secret.py (no bw or bws)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import adguard_secret as a  # noqa: E402


class Logins(unittest.TestCase):
    def test_keeps_complete_logins_with_web_url(self):
        items = [
            {"type": 1, "name": "AdGuard", "login": {"username": "admin", "password": "p",
                                                     "uris": [{"uri": "androidapp://x"}, {"uri": "http://192.168.50.53/"}]}},
            {"type": 1, "name": "AdGuard old", "login": {"username": "admin", "password": None}},
            {"type": 2, "name": "AdGuard note"},
            {"type": 1, "name": "AdGuard no url", "login": {"username": "u", "password": "q", "uris": None}},
        ]
        self.assertEqual(a.logins(items), [("AdGuard", "admin", "p", "http://192.168.50.53"),
                                           ("AdGuard no url", "u", "q", None)])


if __name__ == "__main__":
    unittest.main()
