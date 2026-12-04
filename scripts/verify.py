#!/usr/bin/env python3
"""Check the live controller matches what this config says it should be.

Reads `tofu output -json expected` on stdin and compares it with the
controller using GET requests only (it never changes anything):
networks (VLAN, subnet, mDNS), zone membership, `tofu:` policies being
present and enabled, SSID -> network mapping, DHCP reservations and the
HomeBase port's native VLAN, and Proxmox guests left on Default. Exits non-zero
on any mismatch.

    mise run verify          # or: ./bin/tf output -json expected | ./bin/tf-env python3 scripts/verify.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from unifi_api import Client  # noqa: E402  (shared read-only HTTP client)

PROXMOX_OUI = "bc:24:11:"  # MAC prefix Proxmox gives new VM and container NICs


def main():
    exp = json.load(sys.stdin)
    c = Client()
    v1, v2 = c.v1, c.v2

    ok, bad, notes = [], [], []

    def check(cond, msg):
        (ok if cond else bad).append(msg)

    nets = c.get(v1 + "/rest/networkconf")
    check(bool(nets), f"controller reachable ({len(nets)} networks readable)")
    by_id = {n["_id"]: n for n in nets}
    for key, nid in sorted((exp.get("adopted_networks") or {}).items()):
        check(nid in by_id, f"existing network for {key} still there ({by_id.get(nid, {}).get('name')!r})")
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
        pols = {p.get("name"): p for p in c.get(v2 + "/firewall-policies")}
        for pname in exp.get("policies", []):
            check(pname in pols and pols[pname].get("enabled", True), f"policy '{pname}' present and enabled")

    if exp.get("wlans"):
        wl = {w.get("name"): w for w in c.get(v1 + "/rest/wlanconf")}
        for ssid, net in exp["wlans"].items():
            w = wl.get(ssid) or {}
            ppsk = ({id_to_name.get(k.get("networkconf_id")) for k in w.get("private_preshared_keys") or []}
                    if w.get("private_preshared_keys_enabled") else set())
            # With private pre-shared keys on, each key picks the network, so the
            # SSID's own network setting no longer decides where devices land.
            got = id_to_name.get(w.get("networkconf_id"))
            check(bool(w) and (got == net or net in ppsk),
                  f"SSID {ssid} -> {net} (got {'missing' if not w else got}{', keys: ' + ', '.join(sorted(x for x in ppsk if x)) if ppsk else ''})")
            if w and ssid.endswith("-IoT") and "Cameras" in by_name:
                check("Cameras" in ppsk, f"SSID {ssid} has a Cameras key (if not: mise run wifi:ppsk)")

    if exp.get("reservations"):
        users = {u.get("mac", "").lower(): u for u in c.get(v1 + "/rest/user")}
        for mac, ip in exp["reservations"].items():
            u = users.get(mac, {})
            check(u.get("use_fixedip") and u.get("fixed_ip") == ip, f"reservation {mac} -> {ip} (got {u.get('fixed_ip')})")

    if exp.get("device_assignments"):
        clients = {cl.get("mac", "").lower(): cl for cl in c.get(v1 + "/stat/sta")}
        for mac, net in sorted(exp["device_assignments"].items()):
            cl = clients.get(mac)
            if not cl:
                continue  # not connected right now
            got = id_to_name.get(cl.get("network_id")) or cl.get("network")
            name = cl.get("name") or cl.get("hostname") or mac
            if cl.get("is_wired"):
                check(got == net, f"device {name} on {net} (got {got}; mise run devices:assign moves its port)")
            elif got != net:
                notes.append(f"device {name} is on {got}, assigned {net}: rejoin it with the matching Wi-Fi or key")

    # Proxmox guests (Proxmox's own MAC prefix) left on Default sit next to the UniFi gear.
    assigned = exp.get("device_assignments") or {}
    for cl in c.get(v1 + "/stat/sta") if "Homelab" in by_name else []:
        mac = cl.get("mac", "").lower()
        net = id_to_name.get(cl.get("network_id")) or cl.get("network")
        if mac.startswith(PROXMOX_OUI) and net == "Default" and assigned.get(mac) != "Default":
            name = cl.get("name") or cl.get("hostname") or mac
            check(False, f"Proxmox guest {name} is on Default (mise run proxmox:tags moves it to Homelab; "
                         "choose Default in mise run devices:assign to keep it there)")

    hb = exp.get("homebase_port")
    if hb:
        dev = next((d for d in c.get(v1 + "/stat/device") if d.get("mac", "").lower() == hb["switch_mac"]), None)
        po = next((o for o in (dev or {}).get("port_overrides", []) if o.get("port_idx") == hb["port"]), {})
        check(id_to_name.get(po.get("native_networkconf_id")) == hb["network"], f"HomeBase port {hb['port']} native VLAN {hb['network']}")

    for m in ok:
        print(f"  ok    {m}")
    for m in bad:
        print(f"  FAIL  {m}")
    for m in notes:
        print(f"  note  {m}")
    print(f"\nstage {exp.get('stage')}: {len(ok)} ok, {len(bad)} failed")
    if exp.get("stage") == 0 and not bad:
        print("Stage 0 only imports: nothing on the controller changed, so there's nothing more to check.\n"
              "Next (README, Rollout): mise run stage -- 1, then mise run plan.")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
