"""Offline tests for scripts/dns_check.py (no AdGuard, no controller)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import dns_check  # noqa: E402

CLIENTS = [
    {"network": "IoT", "ip": "192.168.20.30", "hostname": "plug", "mac": "aa:bb:cc:00:00:01"},
    {"network": "Trusted", "ip": "192.168.10.40", "name": "TV box", "mac": "aa:bb:cc:00:00:02"},
    {"network": "Default", "ip": "192.168.1.5", "name": "switch", "mac": "aa:bb:cc:00:00:03"},
    {"network": "Homelab", "ip": "192.168.50.53", "name": "adguard", "mac": "aa:bb:cc:00:00:04"},
    {"network": "Trusted", "ip": "192.168.10.41", "name": "laptop", "mac": "aa:bb:cc:00:00:05"},
]


class Report(unittest.TestCase):
    def test_query_counts(self):
        stats = {"top_clients": [{"192.168.20.30": 120}, {"laptop": 3}, {"192.168.20.30": 5}]}
        self.assertEqual(dns_check.query_counts(stats), {"192.168.20.30": 125, "laptop": 3})
        self.assertEqual(dns_check.query_counts({}), {})

    def test_flags_quiet_devices_on_adguard_networks_only(self):
        counts = {"192.168.20.30": 500, "laptop": 40}
        rows, suspects = dns_check.report(CLIENTS, counts, {"IoT", "Trusted", "Homelab"},
                                          skip_ips={"192.168.50.53"})
        self.assertEqual({r[2] for r in rows}, {"192.168.20.30", "192.168.10.40", "192.168.10.41"})
        self.assertEqual([(r[1], r[3]) for r in suspects], [("TV box", 0)])


class BaseUrl(unittest.TestCase):
    def test_strips_paths(self):
        self.assertEqual(dns_check.base_url("http://192.168.50.53/login.html"), "http://192.168.50.53")
        self.assertEqual(dns_check.base_url("https://adguard.home.arpa:3000/#settings"), "https://adguard.home.arpa:3000")
        self.assertEqual(dns_check.base_url("http://192.168.50.53/"), "http://192.168.50.53")


if __name__ == "__main__":
    unittest.main()
