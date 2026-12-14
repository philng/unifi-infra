#!/usr/bin/env python3
"""Check the live controller matches what this config says it should be.

Reads `tofu output -json expected` on stdin and compares it with the
controller using GET requests only (it never changes anything):
networks (VLAN, subnet, mDNS), zone membership, `tofu:` policies being
present, enabled and in order, zone pairs the console blocks by default even
without the `tofu:` policies, SSID -> network mapping, intrusion prevention,
DHCP reservations and their
local DNS names, device assignments and Proxmox guests left on Default. Exits
non-zero on any mismatch.

    mise run verify          # or: ./bin/tf output -json expected | ./bin/tf-env python3 scripts/verify.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from unifi_api import Client  # noqa: E402  (shared read-only HTTP client)
from move_ports import PROXMOX_OUI, assignments, vm_hosts  # noqa: E402
from wlan_ppsk import band_ok  # noqa: E402


def read_ips(c):
    for s in c.get(c.v1 + "/get/setting/ips"):
        if s.get("key") == "ips":
            return s
    return None


def wanted_ips(ips, name_to_id):
    """The IPS fields security.tf sets, with network names turned into IDs. Raises KeyError for a missing network."""
    return {
        "ips_mode": ips["mode"],
        "advanced_filtering_preference": "manual",
        "enabled_networks": [name_to_id[n] for n in ips["networks"]],
        "enabled_categories": list(ips["categories"]),
    }


def differences(current, wanted):
    """The wanted fields whose value differs from current (lists compared as sets)."""
    out = {}
    for k, v in wanted.items():
        have = current.get(k)
        same = set(have or []) == set(v) if isinstance(v, list) else have == v
        if not same:
            out[k] = v
    return out


def order_problems(pols, order):
    """Zone pairs whose policies run in the wrong order. pols: name -> policy
    (with the controller's "index"); order: lists of names in the order they
    must run. Policies missing from pols are reported by the presence check."""
    out = []
    for names in order:
        idx = [pols[n].get("index") for n in names if n in pols]
        if any(i is None for i in idx):
            continue
        if idx != sorted(idx):
            out.append(names)
    return out


def catch_all(p):
    """True for an enabled policy that matches every new connection of its zone
    pair: any protocol, address and port, all connection states, always on."""
    s, d = p.get("source") or {}, p.get("destination") or {}
    return (p.get("enabled", True)
            and (p.get("connection_state_type") or "ALL") == "ALL"
            and (p.get("protocol") or "all") == "all"
            and all((x.get("matching_target") or "ANY") == "ANY" for x in (s, d))
            and all((x.get("port_matching_type") or "ANY") == "ANY" for x in (s, d))
            and ((p.get("schedule") or {}).get("mode") or "ALWAYS") == "ALWAYS")


def default_verdict(policies, src_id, dst_id):
    """The policy that decides a new connection from zone src_id to zone
    dst_id when the `tofu:` policies are left out: the first catch-all policy
    of the pair by index (the console's own defaults sort last). None if the
    pair has none."""
    pair = [p for p in policies
            if (p.get("source") or {}).get("zone_id") == src_id
            and (p.get("destination") or {}).get("zone_id") == dst_id
            and not (p.get("name") or "").startswith("tofu: ")
            and catch_all(p)]
    pair.sort(key=lambda p: p.get("index") if p.get("index") is not None else float("inf"))
    return pair[0] if pair else None


# Wi-Fi settings that stop devices on the same SSID from reaching each other
# (phone apps then can't connect to speakers and casting devices).
PEER_BLOCKERS = {
    "bc_filter_enabled": "Multicast and Broadcast Control",
    "proxy_arp": "Proxy ARP",
    "l2_isolation": "Client Device Isolation",
}


def peer_blockers(wlan):
    """Names of the settings on this SSID that keep its devices apart."""
    return [label for key, label in PEER_BLOCKERS.items() if wlan.get(key)]


def main():
    exp = json.load(sys.stdin)
    c = Client()
    v1, v2 = c.v1, c.v2

    ok, bad, notes = [], [], []

    def check(cond, msg):
        (ok if cond else bad).append(msg)

    nets = c.get(v1 + "/rest/networkconf")
    check(bool(nets), f"controller reachable ({len(nets)} networks readable)")
    by_name = {n.get("name"): n for n in nets}
    id_to_name = {n["_id"]: n.get("name") for n in nets}

    for name, want in exp.get("networks", {}).items():
        n = by_name.get(name)
        if not n:
            check(False, f"network {name} exists")
            continue
        check(str(n.get("vlan")) == str(want["vlan"]), f"network {name} VLAN {want['vlan']} (got {n.get('vlan')})")
        check(n.get("ip_subnet") == want["subnet"], f"network {name} subnet {want['subnet']} (got {n.get('ip_subnet')})")
        if want["mdns"]:
            check(bool(n.get("mdns_enabled")), f"network {name} mDNS on (got {n.get('mdns_enabled')})")
        elif n.get("mdns_enabled"):
            # The console can keep mDNS on whatever the API sends (README: mDNS reflector).
            notes.append(f"network {name} has mDNS on (planned off); turn it off in the UniFi app if you want")

    if exp.get("zones") or exp.get("policies"):
        zones = c.get(v2 + "/firewall/zone")
        zmap = {z.get("name"): {id_to_name.get(i) for i in z.get("network_ids", [])} for z in zones}
        for zname, members in exp.get("zones", {}).items():
            check(zname in zmap and set(members) <= zmap[zname], f"zone {zname} contains {members} (got {sorted(x for x in zmap.get(zname, []) if x)})")
        pol_list = c.get(v2 + "/firewall-policies")
        pols = {p.get("name"): p for p in pol_list}
        for pname in exp.get("policies", []):
            check(pname in pols and pols[pname].get("enabled", True), f"policy '{pname}' present and enabled")
        wrong = order_problems(pols, exp.get("policy_order") or [])
        for names in wrong:
            check(False, "policies in order " + " > ".join(names)
                  + " (drag them into this order in the UniFi app: Settings > Security > Zone Matrix)")
        if exp.get("policy_order") and not wrong:
            check(True, f"allows run before blocks in {len(exp['policy_order'])} zone pairs")
        zone_id = {z.get("name"): z.get("_id") or z.get("id") for z in zones}
        for src, dst in exp.get("default_block") or []:
            p = default_verdict(pol_list, zone_id.get(src), zone_id.get(dst))
            action = (p or {}).get("action")
            got = f"{action} from '{p.get('name')}'" if p else "no catch-all policy"
            check(action in ("BLOCK", "REJECT"),
                  f"{src} -> {dst} blocked by the console even without the tofu: policies (got {got})")

    if exp.get("wlans"):
        wl = {w.get("name"): w for w in c.get(v1 + "/rest/wlanconf")}
        for ssid, net in exp["wlans"].items():
            w = wl.get(ssid) or {}
            ppsk = ({id_to_name.get(k.get("networkconf_id")) for k in w.get("private_preshared_keys") or []}
                    if w.get("private_preshared_keys_enabled") else set())
            # With private pre-shared keys on, each key picks the network, so the
            # SSID's own network setting no longer decides where devices land.
            got = id_to_name.get(w.get("networkconf_id"))
            keys = ", ".join(sorted(x for x in ppsk if x))
            if not w:
                check(False, f"SSID {ssid} -> {net} (SSID missing)")
            elif got == net:
                check(True, f"SSID {ssid} -> {net}" + (f" (keys: {keys})" if keys else ""))
            else:
                check(net in ppsk, f"SSID {ssid} -> {net} " + (
                    f"(by its {net} key; keys: {keys})" if net in ppsk else f"(got {got}; keys: {keys or 'none'})"))
            if w and ssid.endswith("-IoT") and "Cameras" in by_name:
                check("Cameras" in ppsk, f"SSID {ssid} has a Cameras key (if not: mise run wifi:ppsk)")
            if w and ssid.endswith("-IoT"):
                check(band_ok(w), f"SSID {ssid} is 2.4 GHz only (if not: mise run wifi:ppsk)")
            if w and net == "Trusted":
                on = peer_blockers(w)
                check(not on, f"SSID {ssid} lets its devices reach each other" + (
                    f" (turn off in the UniFi app: {', '.join(on)})" if on else ""))

    want_ips = exp.get("ips")
    if want_ips:
        have = read_ips(c) or {}
        try:
            left = differences(have, wanted_ips(want_ips, {n.get("name"): n["_id"] for n in nets}))
        except KeyError as e:
            left = {"enabled_networks": f"network {e} missing"}
        check(not left, f"IPS {want_ips['mode']} on {len(want_ips['networks'])} networks (if not: mise run plan, then apply)"
              + (f" (got mode {have.get('ips_mode')})" if left else ""))

    sta = c.get(v1 + "/stat/sta")
    clients = {cl.get("mac", "").lower(): cl for cl in sta}
    if exp.get("reservations"):
        users = {u.get("mac", "").lower(): u for u in c.get(v1 + "/rest/user")}
        for mac, ip in exp["reservations"].items():
            u = users.get(mac, {})
            check(u.get("use_fixedip") and u.get("fixed_ip") == ip, f"reservation {mac} -> {ip} (got {u.get('fixed_ip')})")
            name = (exp.get("dns_names") or {}).get(mac)
            if name:
                got = u.get("local_dns_record") if u.get("local_dns_record_enabled", True) else None
                check(got == name, f"local DNS name {name} -> {ip} (got {got})")
            cl = clients.get(mac)
            if cl and cl.get("ip") and cl.get("ip") != ip:
                name = cl.get("name") or cl.get("hostname") or mac
                check(False, f"{name} is using {cl.get('ip')}, not its reserved {ip} (a fixed IP set on the device "
                             "itself, or an old lease: reboot it; for a Proxmox container, mise run proxmox:tags)")

    hosts = vm_hosts(sta)
    assigned = assignments(exp)
    if assigned:
        for mac, net in sorted(assigned.items()):
            cl = clients.get(mac)
            if not cl:
                continue  # not connected right now
            got = id_to_name.get(cl.get("network_id")) or cl.get("network")
            name = cl.get("name") or cl.get("hostname") or mac
            if mac in hosts and net != "Default":
                check(got == net, f"device {name} on {net} (got {got}; it's the Proxmox host, which stays on "
                                  "Default: choose d for it in mise run devices:assign -- --all)")
            elif cl.get("is_wired"):
                fix = "mise run proxmox:tags" if mac.startswith(PROXMOX_OUI) else "mise run devices:assign moves its port"
                check(got == net, f"device {name} on {net} (got {got}; {fix})")
            elif got != net:
                notes.append(f"device {name} is on {got}, assigned {net}: rejoin it with the matching Wi-Fi or key")

    # Proxmox guests (Proxmox's own MAC prefix) left on Default sit next to the UniFi gear.
    for cl in sta if "Homelab" in by_name else []:
        mac = cl.get("mac", "").lower()
        net = id_to_name.get(cl.get("network_id")) or cl.get("network")
        if mac.startswith(PROXMOX_OUI) and net == "Default" and assigned.get(mac) != "Default":
            name = cl.get("name") or cl.get("hostname") or mac
            check(False, f"Proxmox guest {name} is on Default (mise run proxmox:tags moves it to Homelab; "
                         "choose Default in mise run devices:assign to keep it there)")

    for m in ok:
        print(f"  ok    {m}")
    for m in bad:
        print(f"  FAIL  {m}")
    for m in notes:
        print(f"  note  {m}")
    print(f"\n{len(ok)} ok, {len(bad)} failed")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
