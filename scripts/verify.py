#!/usr/bin/env python3
"""Check the live controller matches what this config says it should be.

Reads `tofu output -json expected` on stdin and compares it with the
controller using GET requests only (it never changes anything):
networks (VLAN, subnet, mDNS), zone membership, `tofu:` policies being
present and enabled, SSID -> network mapping, DHCP reservations and the
HomeBase port's native VLAN. Exits non-zero on any mismatch.

    mise run verify          # or: ./bin/tf output -json expected | ./bin/tf-env python3 scripts/verify.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from discover import get  # noqa: E402  (same read-only HTTP helper)


def main():
    exp = json.load(sys.stdin)
    api = os.environ.get("UNIFI_API", "").rstrip("/")
    key = os.environ.get("UNIFI_API_KEY")
    site = os.environ.get("UNIFI_SITE", "default")
    insecure = os.environ.get("UNIFI_INSECURE", "").lower() in ("1", "true", "yes")
    if not api or not key:
        sys.exit("UNIFI_API and UNIFI_API_KEY must be set (run via mise/bws).")
    base, v1, v2 = api + "/proxy/network", f"/api/s/{site}", f"/v2/api/site/{site}"

    ok, bad = [], []

    def check(cond, msg):
        (ok if cond else bad).append(msg)

    nets = get(base, key, v1 + "/rest/networkconf", insecure)
    by_name = {n.get("name"): n for n in nets}
    id_to_name = {n["_id"]: n.get("name") for n in nets}

    for name, want in exp.get("networks", {}).items():
        n = by_name.get(name)
        if not n:
            check(False, f"network {name} exists")
            continue
        check(str(n.get("vlan")) == str(want["vlan"]), f"network {name} VLAN {want['vlan']} (got {n.get('vlan')})")
        check(n.get("ip_subnet") == want["subnet"], f"network {name} subnet {want['subnet']} (got {n.get('ip_subnet')})")
        check(bool(n.get("mdns_enabled")) == want["mdns"], f"network {name} mDNS {'on' if want['mdns'] else 'off'} (got {n.get('mdns_enabled')})")

    if exp.get("zones") or exp.get("policies"):
        zones = get(base, key, v2 + "/firewall/zone", insecure)
        zmap = {z.get("name"): {id_to_name.get(i) for i in z.get("network_ids", [])} for z in zones}
        for zname, members in exp.get("zones", {}).items():
            check(zname in zmap and set(members) <= zmap[zname], f"zone {zname} contains {members} (got {sorted(x for x in zmap.get(zname, []) if x)})")
        pols = {p.get("name"): p for p in get(base, key, v2 + "/firewall-policies", insecure)}
        for pname in exp.get("policies", []):
            check(pname in pols and pols[pname].get("enabled", True), f"policy '{pname}' present and enabled")

    if exp.get("wlans"):
        wl = {w.get("name"): w for w in get(base, key, v1 + "/rest/wlanconf", insecure)}
        for ssid, net in exp["wlans"].items():
            w = wl.get(ssid)
            check(w is not None and id_to_name.get(w.get("networkconf_id")) == net, f"SSID {ssid} -> {net}")

    if exp.get("reservations"):
        users = {u.get("mac", "").lower(): u for u in get(base, key, v1 + "/rest/user", insecure)}
        for mac, ip in exp["reservations"].items():
            u = users.get(mac, {})
            check(u.get("use_fixedip") and u.get("fixed_ip") == ip, f"reservation {mac} -> {ip} (got {u.get('fixed_ip')})")

    hb = exp.get("homebase_port")
    if hb:
        dev = next((d for d in get(base, key, v1 + "/stat/device", insecure) if d.get("mac", "").lower() == hb["switch_mac"]), None)
        po = next((o for o in (dev or {}).get("port_overrides", []) if o.get("port_idx") == hb["port"]), {})
        check(id_to_name.get(po.get("native_networkconf_id")) == hb["network"], f"HomeBase port {hb['port']} native VLAN {hb['network']}")

    for m in ok:
        print(f"  ok    {m}")
    for m in bad:
        print(f"  FAIL  {m}")
    print(f"\nstage {exp.get('stage')}: {len(ok)} ok, {len(bad)} failed")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
