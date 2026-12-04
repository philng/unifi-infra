"""Offline tests for discover.py's network matching (no controller)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import discover  # noqa: E402

VLANS = {**discover.PLAN_VLANS, 50: "homelab"}


def nets(*rows):
    return [({"_id": i, "name": name}, vlan) for i, name, vlan in rows]


class MatchNetworks(unittest.TestCase):
    def test_name_beats_vlan(self):
        # An existing IoT on the plan's Cameras VLAN is IoT, not Cameras.
        got = discover.match_networks(nets(("d", "Default", None), ("t", "Trusted", 10), ("i", "IoT", 30)), VLANS)
        self.assertEqual(got, {"t": "trusted", "i": "iot"})

    def test_vlan_fallback_and_case(self):
        got = discover.match_networks(nets(("c", "Cams", 30), ("g", "guest", 99)), VLANS)
        self.assertEqual(got, {"c": "cameras", "g": "guest"})

    def test_untagged_and_duplicates_not_matched(self):
        got = discover.match_networks(nets(("d", "IoT", None), ("a", "IoT", 20), ("b", "IoT", 21)), VLANS)
        self.assertEqual(got, {"a": "iot"})


if __name__ == "__main__":
    unittest.main()
