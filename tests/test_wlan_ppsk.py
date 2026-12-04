"""Offline tests for scripts/wlan_ppsk.py (no controller)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import wlan_ppsk  # noqa: E402

WANTED = [{"networkconf_id": "iot", "password": "a"}, {"networkconf_id": "cam", "password": "b"}]


class Keys(unittest.TestCase):
    def test_keeps_other_keys_and_replaces_ours(self):
        existing = [{"networkconf_id": "lab", "password": "x"}, {"networkconf_id": "cam", "password": "old"}]
        self.assertEqual(wlan_ppsk.desired_keys(existing, WANTED), [existing[0]] + WANTED)

    def test_has_keys_needs_enabled_and_all(self):
        self.assertTrue(wlan_ppsk.has_keys({"private_preshared_keys_enabled": True, "private_preshared_keys": WANTED}, WANTED))
        self.assertFalse(wlan_ppsk.has_keys({"private_preshared_keys_enabled": False, "private_preshared_keys": WANTED}, WANTED))
        self.assertFalse(wlan_ppsk.has_keys({"private_preshared_keys_enabled": True, "private_preshared_keys": WANTED[:1]}, WANTED))


if __name__ == "__main__":
    unittest.main()
