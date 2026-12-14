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


class PeerBlockers(unittest.TestCase):
    def test_none_on(self):
        self.assertEqual(verify.peer_blockers({"bc_filter_enabled": False, "proxy_arp": False}), [])

    def test_lists_what_is_on(self):
        self.assertEqual(verify.peer_blockers({"bc_filter_enabled": True, "proxy_arp": True, "l2_isolation": False}),
                         ["Multicast and Broadcast Control", "Proxy ARP"])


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


def pol(name, action, idx, **kw):
    p = {"name": name, "action": action, "index": idx, "enabled": True,
         "connection_state_type": "ALL", "protocol": "all",
         "source": {"zone_id": "z_iot", "matching_target": "ANY"},
         "destination": {"zone_id": "z_trusted", "matching_target": "ANY", "port_matching_type": "ANY"}}
    p.update(kw)
    return p


class DefaultVerdict(unittest.TestCase):
    def verdict(self, pols):
        p = verify.default_verdict(pols, "z_iot", "z_trusted")
        return p and p["name"]

    def test_console_default_decides_without_tofu_policies(self):
        pols = [pol("tofu: iot-to-trusted", "ALLOW", 10000),
                pol("Block All Traffic", "BLOCK", 2147483647, predefined=True)]
        self.assertEqual(self.verdict(pols), "Block All Traffic")

    def test_first_catch_all_by_index_wins(self):
        pols = [pol("Block All Traffic", "BLOCK", 2147483647, predefined=True),
                pol("my allow", "ALLOW", 10001)]
        self.assertEqual(self.verdict(pols), "my allow")

    def test_narrow_return_disabled_and_scheduled_policies_dont_decide(self):
        pols = [pol("returns", "ALLOW", 1, connection_state_type="RESPOND_ONLY"),
                pol("one host", "ALLOW", 2, destination={"zone_id": "z_trusted", "matching_target": "IP", "ips": ["x"]}),
                pol("dns", "ALLOW", 3, protocol="tcp_udp"),
                pol("off", "ALLOW", 4, enabled=False),
                pol("evenings", "ALLOW", 5, schedule={"mode": "EVERY_DAY"}),
                pol("Block All Traffic", "BLOCK", 2147483647, predefined=True)]
        self.assertEqual(self.verdict(pols), "Block All Traffic")

    def test_other_pairs_and_no_catch_all(self):
        pols = [pol("other pair", "BLOCK", 1, source={"zone_id": "z_cameras"})]
        self.assertIsNone(self.verdict(pols))


if __name__ == "__main__":
    unittest.main()
