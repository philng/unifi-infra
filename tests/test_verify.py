"""Offline tests for scripts/verify.py helpers (no controller)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import verify  # noqa: E402

IPS = {"mode": "ips", "networks": ["Trusted", "Default"], "categories": ["botcc", "emerging-malware"]}
IDS = {"Trusted": "n1", "Default": "n0"}


class Ips(unittest.TestCase):
    def test_wanted_maps_names_to_ids(self):
        self.assertEqual(verify.wanted_ips(IPS, IDS),
                         {"ips_mode": "ips", "advanced_filtering_preference": "manual",
                          "enabled_networks": ["n1", "n0"],
                          "enabled_categories": ["botcc", "emerging-malware"]})

    def test_missing_network_raises(self):
        with self.assertRaises(KeyError):
            verify.wanted_ips(IPS, {"Trusted": "n1"})

    def test_differences_ignore_list_order(self):
        cur = {"ips_mode": "ips", "advanced_filtering_preference": "manual",
               "enabled_networks": ["n0", "n1"], "enabled_categories": ["emerging-malware", "botcc"]}
        self.assertEqual(verify.differences(cur, verify.wanted_ips(IPS, IDS)), {})

    def test_differences_from_disabled(self):
        cur = {"ips_mode": "disabled", "advanced_filtering_preference": "disabled",
               "enabled_networks": [], "enabled_categories": []}
        self.assertEqual(set(verify.differences(cur, verify.wanted_ips(IPS, IDS))),
                         {"ips_mode", "advanced_filtering_preference", "enabled_networks", "enabled_categories"})


class Order(unittest.TestCase):
    ORDER = [["tofu: a-to-b-replies", "tofu: a-to-b"]]

    def test_in_order(self):
        pols = {"tofu: a-to-b-replies": {"index": 10000}, "tofu: a-to-b": {"index": 10001}}
        self.assertEqual(verify.order_problems(pols, self.ORDER), [])

    def test_wrong_order(self):
        pols = {"tofu: a-to-b-replies": {"index": 10002}, "tofu: a-to-b": {"index": 10001}}
        self.assertEqual(verify.order_problems(pols, self.ORDER), self.ORDER)

    def test_missing_policy_or_index_is_not_an_order_problem(self):
        self.assertEqual(verify.order_problems({"tofu: a-to-b": {"index": 1}}, self.ORDER), [])
        self.assertEqual(verify.order_problems({"tofu: a-to-b-replies": {}, "tofu: a-to-b": {"index": 1}}, self.ORDER), [])


if __name__ == "__main__":
    unittest.main()
