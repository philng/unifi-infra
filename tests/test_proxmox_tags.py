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


def guest(name, nic, node="pve", kind="qemu", managed=False):
    return {"node": node, "kind": kind, "vmid": 100, "name": name, "status": "running", "nics": {"net0": nic},
            "managed": managed}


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
    def test_tags(self):
        guests = [guest("haos", QEMU), guest("adguard", LXC, kind="lxc"), guest("other", "virtio=AA:BB:CC:00:00:99,bridge=vmbr0")]
        targets = {"aa:bb:cc:00:00:0a": "IoT", "aa:bb:cc:00:00:53": "Homelab"}
        changes, conflicts, notes = pt.plan(guests, targets, VLANS, {("pve", "vmbr0"): True})
        self.assertEqual([(c["guest"]["name"], c["tag"]) for c in changes], [("haos", 20), ("adguard", 50)])
        self.assertEqual(conflicts, [])

    def test_never_changes_the_bridge(self):
        # The host's network is proxmox-infra's: a guest on a bridge that isn't VLAN-aware is skipped.
        targets = {"aa:bb:cc:00:00:0a": "IoT"}
        changes, conflicts, notes = pt.plan([guest("haos", QEMU)], targets, VLANS, {("pve", "vmbr0"): False})
        self.assertEqual((changes, conflicts), ([], []))
        self.assertIn("isn't VLAN-aware", notes[0])
        self.assertIn("proxmox-infra", notes[0])
        self.assertFalse(hasattr(pt, "enable_vlan_aware"))

    def test_proxmox_infra_guests_are_never_changed(self):
        untagged = guest("claude-admin", "virtio=AA:BB:CC:00:01:01,bridge=vmbr0", managed=True)
        tagged = guest("tandoor", "virtio=AA:BB:CC:00:01:02,bridge=vmbr0,tag=50", managed=True, kind="lxc")
        wrong = guest("haos", "virtio=AA:BB:CC:00:01:03,bridge=vmbr0,tag=50", managed=True)
        targets = {"aa:bb:cc:00:01:02": "Homelab", "aa:bb:cc:00:01:03": "IoT"}
        changes, conflicts, notes = pt.plan([untagged, tagged, wrong], targets, VLANS, {("pve", "vmbr0"): True},
                                            default="Homelab")
        self.assertEqual(changes, [])  # not even the untagged one gets the Homelab default
        self.assertEqual(len(conflicts), 1)
        self.assertIn("haos net0: chosen here for IoT (tag 20), but proxmox-infra gives it VLAN tag 50", conflicts[0])
        self.assertIn("lan.yml", conflicts[0])
        self.assertTrue(any("claude-admin net0: created by proxmox-infra" in n for n in notes))
        self.assertTrue(any("tandoor net0: already on Homelab (set by proxmox-infra)" in n for n in notes))

    def test_managed_marker(self):
        self.assertTrue(pt.managed("tofu"))
        self.assertTrue(pt.managed("Tofu;web"))
        self.assertTrue(pt.managed("web tofu"))
        self.assertFalse(pt.managed(""))
        self.assertFalse(pt.managed(None))
        self.assertFalse(pt.managed("tofu-test"))

    def test_already_tagged_and_default(self):
        guests = [guest("a", QEMU + ",tag=20"), guest("b", LXC, kind="lxc")]
        targets = {"aa:bb:cc:00:00:0a": "IoT", "aa:bb:cc:00:00:53": "Default"}
        changes, conflicts, notes = pt.plan(guests, targets, VLANS, {("pve", "vmbr0"): True})
        self.assertEqual([(c["guest"]["name"], c["tag"]) for c in changes], [("b", None)])
        self.assertEqual(conflicts, [])
        self.assertIn("already on IoT", notes[0])

    def test_unassigned_guests_default_to_homelab(self):
        guests = [guest("new", "virtio=AA:BB:CC:00:00:99,bridge=vmbr0"),
                  guest("manual", "virtio=AA:BB:CC:00:00:98,bridge=vmbr0,tag=30"),
                  guest("kept", "virtio=AA:BB:CC:00:00:97,bridge=vmbr0")]
        targets = {"aa:bb:cc:00:00:97": "Default"}  # chosen in devices:assign: stays untagged
        changes, _, _ = pt.plan(guests, targets, VLANS, {("pve", "vmbr0"): True}, default="Homelab")
        self.assertEqual([(c["guest"]["name"], c["tag"]) for c in changes], [("new", 50)])
        self.assertIn("default", changes[0]["why"])
        # Without a default, unassigned guests are left alone.
        self.assertEqual(pt.plan(guests, targets, VLANS, {("pve", "vmbr0"): True})[0], [])

    def test_skipped_guests_are_reported(self):
        hand = guest("clone", "virtio=AA:BB:CC:00:00:77,bridge=vmbr0,tag=20")
        bare = dict(guest("bare", QEMU), nics={})
        changes, _, notes = pt.plan([hand, bare], {}, VLANS, {("pve", "vmbr0"): True}, default="Homelab")
        self.assertEqual(changes, [])
        self.assertTrue(any("clone net0: VLAN tag 20 set by hand" in n and "devices:assign" in n for n in notes))
        self.assertIn("bare: no network device, skipped", notes)
        _, _, notes = pt.plan([guest("vm", QEMU)], {}, VLANS, {("pve", "vmbr0"): True}, default=None)
        self.assertIn("untagged (Default)", notes[0])

    def test_container_fixed_ip_follows_it(self):
        gws = {"Homelab": "192.168.50.1/24", "IoT": "192.168.20.1/24", "Default": "192.168.1.1/24"}
        static = "name=eth0,bridge=vmbr0,hwaddr=AA:BB:CC:00:00:53,ip=192.168.1.53/24,gw=192.168.1.1,type=veth"
        targets = {"aa:bb:cc:00:00:53": "Homelab"}
        # Reserved: gets the reserved address and the new gateway, along with the tag.
        ch, _, _ = pt.plan([guest("adguard", static, kind="lxc")], targets, VLANS, {("pve", "vmbr0"): True},
                           gateways=gws, reserved={"aa:bb:cc:00:00:53": "192.168.50.53"})
        v = ch[0]["value"]
        self.assertIn("ip=dhcp", v)
        self.assertNotIn("gw=", v)
        self.assertIn("tag=50", v)
        self.assertIn("fixed IP", ch[0]["why"])
        # Already tagged but still on the old address: still fixed.
        tagged = static + ",tag=50"
        ch, _, _ = pt.plan([guest("adguard", tagged, kind="lxc")], targets, VLANS, {("pve", "vmbr0"): True},
                           gateways=gws, reserved={})
        self.assertIn("ip=dhcp", ch[0]["value"])
        self.assertNotIn("gw=", ch[0]["value"])
        # Right address already: nothing to do. DHCP: nothing to do.
        ok = tagged.replace("192.168.1.53", "192.168.50.53").replace("gw=192.168.1.1", "gw=192.168.50.1")
        self.assertEqual(pt.plan([guest("a", ok, kind="lxc")], targets, VLANS, {("pve", "vmbr0"): True},
                                 gateways=gws, reserved={"aa:bb:cc:00:00:53": "192.168.50.53"})[0], [])
        self.assertIsNone(pt.lxc_ip_fix(LXC, "192.168.50.1/24"))


class Errors(unittest.TestCase):
    def test_error_detail(self):
        import io
        import urllib.error
        err = urllib.error.HTTPError("u", 400, "Parameter verification failed.", {},
                                     io.BytesIO(b'{"errors":{"bridge_stp":"property is not defined in schema"}}'))
        self.assertIn("bridge_stp: property is not defined", pt.http_error_detail(err))
        self.assertIn("permissions", pt.http_error_detail(urllib.error.HTTPError("u", 403, "x", {}, io.BytesIO(b""))))


class Token(unittest.TestCase):
    def test_shape(self):
        self.assertTrue(proxmox_secret.valid_token("root@pam!unifi-infra=12345678-1234-1234-1234-123456789abc"))
        self.assertFalse(proxmox_secret.valid_token("root@pam=12345678"))


if __name__ == "__main__":
    unittest.main()
