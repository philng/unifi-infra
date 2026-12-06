"""Offline tests for scripts/adguard_local_dns.py (no AdGuard)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import adguard_local_dns as a  # noqa: E402


class Upstreams(unittest.TestCase):
    def test_adds_rule_and_keeps_others(self):
        self.assertEqual(a.updated_upstreams(["https://dns.quad9.net/dns-query"], "home.arpa", "192.168.50.1"),
                         ["https://dns.quad9.net/dns-query", "[/home.arpa/]192.168.50.1", "[//]192.168.50.1"])

    def test_noop_when_present(self):
        self.assertIsNone(a.updated_upstreams(["x", "[/home.arpa/]192.168.50.1", "[//]192.168.50.1"],
                                              "home.arpa", "192.168.50.1"))

    def test_adds_short_name_rule_to_older_setup(self):
        self.assertEqual(a.updated_upstreams(["x", "[/home.arpa/]192.168.50.1"], "home.arpa", "192.168.50.1"),
                         ["x", "[/home.arpa/]192.168.50.1", "[//]192.168.50.1"])

    def test_replaces_older_rules(self):
        self.assertEqual(a.updated_upstreams(["[/home.arpa/]10.0.0.1", "x", "[//]10.0.0.1"], "home.arpa",
                                             "192.168.50.1"),
                         ["x", "[/home.arpa/]192.168.50.1", "[//]192.168.50.1"])


if __name__ == "__main__":
    unittest.main()
