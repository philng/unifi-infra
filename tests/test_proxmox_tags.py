"""Offline tests for scripts/proxmox_tags.py and proxmox_secret.py (no Proxmox)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import proxmox_secret  # noqa: E402
import proxmox_tags as pt  # noqa: E402

QEMU = "virtio=AA:BB:CC:00:00:0A,bridge=vmbr0,firewall=1"
LXC = "name=eth0,bridge=vmbr0,hwaddr=AA:BB:CC:00:00:53,ip=dhcp,tag=30,type=veth"
VLANS = {"IoT": 20, "Homelab": 50, "Default": None}


def guest(name, nic, node="pve", kind="qemu"):
    return {"node": node, "kind": kind, "vmid": 100, "name": name, "status": "running", "nics": {"net0": nic}}


class Nic(unittest.TestCase):
    def test_mac_and_fields(self):
        self.assertEqual(pt.nic_mac(QEMU), "aa:bb:cc:00:00:0a")
        self.assertEqual(pt.nic_mac(LXC), "aa:bb:cc:00:00:53")
        self.assertEqual(pt.nic_field(LXC, "tag"), "30")
        self.assertEqual(pt.nic_field(QEMU, "bridge"), "vmbr0")

    def test_with_tag(self):
        self.assertEqual(pt.with_tag(QEMU, 20), QEMU + ",tag=20")
        self.assertEqual(pt.with_tag(LXC, None), LXC.replace(",tag=30", ""))
        self.assertEqual(pt.with_tag(LXC, 50).count("tag="), 1)


class Plan(unittest.TestCase):
    def test_tags_and_enables_bridge(self):
        guests = [guest("haos", QEMU), guest("adguard", LXC, kind="lxc"), guest("other", "virtio=AA:BB:CC:00:00:99,bridge=vmbr0")]
        targets = {"aa:bb:cc:00:00:0a": "IoT", "aa:bb:cc:00:00:53": "Homelab"}
        changes, enable, notes = pt.plan(guests, targets, VLANS, {("pve", "vmbr0"): False})
        self.assertEqual([(c["guest"]["name"], c["tag"]) for c in changes], [("haos", 20), ("adguard", 50)])
        self.assertEqual(enable, [("pve", "vmbr0")])

    def test_already_tagged_and_default(self):
        guests = [guest("a", QEMU + ",tag=20"), guest("b", LXC, kind="lxc")]
        targets = {"aa:bb:cc:00:00:0a": "IoT", "aa:bb:cc:00:00:53": "Default"}
        changes, enable, notes = pt.plan(guests, targets, VLANS, {("pve", "vmbr0"): True})
        self.assertEqual([(c["guest"]["name"], c["tag"]) for c in changes], [("b", None)])
        self.assertEqual(enable, [])
        self.assertIn("already on IoT", notes[0])


class Token(unittest.TestCase):
    def test_shape(self):
        self.assertTrue(proxmox_secret.valid_token("root@pam!unifi-infra=12345678-1234-1234-1234-123456789abc"))
        self.assertFalse(proxmox_secret.valid_token("root@pam=12345678"))


if __name__ == "__main__":
    unittest.main()
