"""Offline tests for scripts/move_ports.py (no controller)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import move_ports  # noqa: E402

NETS = [{"_id": "n-iot", "name": "IoT", "purpose": "corporate", "ip_subnet": "192.168.20.1/24"},
        {"_id": "n-def", "name": "Default", "purpose": "corporate", "ip_subnet": "192.168.1.1/24"},
        {"_id": "n-wan", "name": "WAN", "purpose": "wan", "ip_subnet": "203.0.113.1/24"}]
SW = "aa:bb:cc:00:00:01"
DEV = {"_id": "d1", "mac": SW, "name": "Switch",
       "port_table": [{"port_idx": 1, "is_uplink": True}, {"port_idx": 3}, {"port_idx": 4}, {"port_idx": 5}],
       "port_overrides": [{"port_idx": 4, "name": "Keep", "native_networkconf_id": "n-def"}]}


def client(mac, port, ip="192.168.1.50", wired=True):
    return {"mac": mac, "is_wired": wired, "sw_mac": SW, "sw_port": port, "ip": ip, "hostname": mac[-2:]}


class Plan(unittest.TestCase):
    def run_plan(self, clients, reservations, admin_ip=None, devices=(DEV,)):
        targets = {mac: move_ports.network_for(ip, NETS) for mac, ip in reservations.items()}
        return move_ports.plan_targets(targets, clients, list(devices), admin_ip)

    def test_moves_single_wired_client(self):
        changes, _ = self.run_plan([client("aa:bb:cc:00:00:11", 3)], {"aa:bb:cc:00:00:11": "192.168.20.11"})
        self.assertEqual([(c[1], c[2]) for c in changes], [(3, "IoT")])

    def test_skips_shared_uplink_admin_already_wifi_offline(self):
        clients = [client("aa:bb:cc:00:00:21", 5), client("aa:bb:cc:00:00:22", 5),   # shared (VM host)
                   client("aa:bb:cc:00:00:31", 1),                                    # uplink
                   client("aa:bb:cc:00:00:41", 3, ip="192.168.1.9"),                  # admin's port
                   client("aa:bb:cc:00:00:51", 4, wired=False)]                       # Wi-Fi
        res = {"aa:bb:cc:00:00:21": "192.168.20.10", "aa:bb:cc:00:00:31": "192.168.20.12",
               "aa:bb:cc:00:00:41": "192.168.20.13", "aa:bb:cc:00:00:51": "192.168.20.14",
               "aa:bb:cc:00:00:99": "192.168.20.15"}                                  # offline
        changes, notes = self.run_plan(clients, res, admin_ip="192.168.1.9")
        self.assertEqual(changes, [])
        self.assertEqual(len(notes), 5)

    def test_already_on_network(self):
        dev = dict(DEV, port_overrides=[{"port_idx": 3, "native_networkconf_id": "n-iot"}])
        changes, notes = self.run_plan([client("aa:bb:cc:00:00:11", 3)], {"aa:bb:cc:00:00:11": "192.168.20.11"},
                                       devices=(dev,))
        self.assertEqual(changes, [])
        self.assertIn("already on IoT", notes[0])


class Override(unittest.TestCase):
    def test_keeps_other_ports_and_sets_native(self):
        out = move_ports.with_override(DEV, 3, "n-iot", "bridge")
        self.assertIn({"port_idx": 4, "name": "Keep", "native_networkconf_id": "n-def"}, out)
        new = next(o for o in out if o["port_idx"] == 3)
        self.assertEqual((new["native_networkconf_id"], new["forward"]), ("n-iot", "native"))


if __name__ == "__main__":
    unittest.main()


class Assignments(unittest.TestCase):
    def test_file_wins_over_tofu_output(self):
        import json
        import tempfile
        exp = {"device_assignments": {"AA:BB:CC:00:00:01": "Homelab"}}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"device_assignments": {"aa:bb:cc:00:00:01": "Default"}}, f)
        try:
            self.assertEqual(move_ports.assignments(exp, f.name), {"aa:bb:cc:00:00:01": "Default"})
        finally:
            os.remove(f.name)
        self.assertEqual(move_ports.assignments(exp, "/nonexistent"), {"aa:bb:cc:00:00:01": "Homelab"})
