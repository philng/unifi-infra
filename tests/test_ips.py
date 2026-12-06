"""Offline tests for scripts/ips.py (no controller)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import ips  # noqa: E402

IPS = {"mode": "ips", "networks": ["Trusted", "Default"], "categories": ["botcc", "emerging-malware"]}
IDS = {"Trusted": "n1", "Default": "n0"}


class Ips(unittest.TestCase):
    def test_wanted_maps_names_to_ids(self):
        self.assertEqual(ips.wanted_fields(IPS, IDS),
                         {"ips_mode": "ips", "advanced_filtering_preference": "manual",
                          "enabled_networks": ["n1", "n0"],
                          "enabled_categories": ["botcc", "emerging-malware"]})

    def test_missing_network_raises(self):
        with self.assertRaises(KeyError):
            ips.wanted_fields(IPS, {"Trusted": "n1"})

    def test_differences_ignore_list_order(self):
        cur = {"ips_mode": "ips", "advanced_filtering_preference": "manual",
               "enabled_networks": ["n0", "n1"], "enabled_categories": ["emerging-malware", "botcc"]}
        self.assertEqual(ips.differences(cur, ips.wanted_fields(IPS, IDS)), {})

    def test_differences_from_disabled(self):
        cur = {"ips_mode": "disabled", "advanced_filtering_preference": "disabled",
               "enabled_networks": [], "enabled_categories": []}
        self.assertEqual(set(ips.differences(cur, ips.wanted_fields(IPS, IDS))),
                         {"ips_mode", "advanced_filtering_preference", "enabled_networks", "enabled_categories"})

    def test_updated_keeps_other_fields(self):
        cur = {"_id": "x", "key": "ips", "ips_mode": "disabled", "memory_optimized": True,
               "suppression": {"alerts": [1]}, "some_newer_field": "kept"}
        body = ips.updated(cur, ips.wanted_fields(IPS, IDS))
        self.assertEqual(body["ips_mode"], "ips")
        self.assertEqual((body["_id"], body["memory_optimized"], body["suppression"], body["some_newer_field"]),
                         ("x", True, {"alerts": [1]}, "kept"))
        self.assertEqual(cur["ips_mode"], "disabled")


if __name__ == "__main__":
    unittest.main()
