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


class Band(unittest.TestCase):
    OK = {"private_preshared_keys_enabled": True, "private_preshared_keys": WANTED}

    def test_band_ok(self):
        self.assertTrue(wlan_ppsk.band_ok({"wlan_bands": ["2g"], "wlan_band": "both"}))
        self.assertTrue(wlan_ppsk.band_ok({"wlan_band": "2g"}))
        self.assertFalse(wlan_ppsk.band_ok({"wlan_bands": ["2g", "5g"]}))
        self.assertFalse(wlan_ppsk.band_ok({"wlan_band": "both", "wlan_bands": []}))

    def test_changes_sends_only_what_differs(self):
        self.assertEqual(wlan_ppsk.changes(dict(self.OK, wlan_bands=["2g"]), WANTED), {})
        self.assertEqual(wlan_ppsk.changes(dict(self.OK, wlan_bands=["2g", "5g"]), WANTED), wlan_ppsk.BAND_2G)
        both = wlan_ppsk.changes({"wlan_band": "both"}, WANTED)
        self.assertEqual(both["private_preshared_keys"], WANTED)
        self.assertEqual(both["wlan_band"], "2g")
        keys_only = wlan_ppsk.changes({"wlan_bands": ["2g"]}, WANTED)
        self.assertNotIn("wlan_band", keys_only)


if __name__ == "__main__":
    unittest.main()
