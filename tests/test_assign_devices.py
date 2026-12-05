"""Offline tests for scripts/assign_devices.py (no controller)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import assign_devices as ad  # noqa: E402


class Suggest(unittest.TestCase):
    def check(self, want, **client):
        self.assertEqual(ad.suggest(client)[0], want, client)

    def test_rules(self):
        self.check("Cameras", hostname="eufy-homebase", oui="Anker")
        self.check("Trusted", name="eufy Smart Lock", oui="Anker")
        self.check("Trusted", hostname="Speediance-GM2")
        self.check("Trusted", name="Living Room", oui="Sonos, Inc.")
        self.check("Trusted", hostname="WiiM-Pro", oui="Linkplay Technology")
        self.check("IoT", hostname="Lutron-0123")
        self.check("Homelab", hostname="pve01", oui="Intel")
        self.check("Trusted", hostname="Philips-iPhone", oui="Apple, Inc.")
        self.check("Trusted", name="Living Room Apple TV", oui="Apple, Inc.")
        self.check("Trusted", hostname="HomePod-Kitchen", oui="Apple, Inc.")
        self.check("Default", name="U7 Pro", oui="Ubiquiti Inc")
        self.check("IoT", hostname="", oui="")  # unknown: safest guess

    def test_spring_is_not_ring(self):
        self.assertNotEqual(ad.suggest({"hostname": "springfield-laptop"})[0], "Cameras")

    def test_reservation_wins(self):
        self.assertEqual(ad.suggest({"hostname": "pve-haos"}, "IoT"), ("IoT", "reservation in this config"))


class Choice(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(ad.parse_choice("", "IoT"), "IoT")
        self.assertEqual(ad.parse_choice("c", "IoT"), "Cameras")
        self.assertEqual(ad.parse_choice("homelab", "IoT"), "Homelab")
        self.assertIsNone(ad.parse_choice("s", "IoT"))
        self.assertEqual(ad.parse_choice("x", "IoT"), "invalid")

    def test_wifi_hint(self):
        self.assertIn("Cameras key", ad.wifi_hint("Cameras", "Net"))
        self.assertIn("no Wi-Fi", ad.wifi_hint("Homelab", "Net"))


if __name__ == "__main__":
    unittest.main()
