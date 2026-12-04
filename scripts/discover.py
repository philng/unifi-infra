#!/usr/bin/env python3
"""Read the UniFi controller's current config (read-only) and write:

  discovered.auto.tfvars.json   IDs of existing objects that match this config
                                (same VLAN / SSID / zone / policy name), so
                                imports.tf adopts them instead of duplicating.
  existing_imports.tf           import blocks for everything else, imported
                                read-only as unifi_<type>.existing_<name>.
  clients.auto.tfvars.json      MACs of Home Assistant and the Lutron bridge,
                                found by hostname, for their DHCP reservations.
  switch_ports.auto.tfvars.json existing port overrides on the HomeBase switch
                                (only with --homebase-switch-mac).
  discovery/summary.txt         human-readable inventory (gitignored).

It never writes to the controller: only HTTP GETs are issued.

Env: UNIFI_API (e.g. https://192.168.1.1), UNIFI_API_KEY, optional UNIFI_SITE,
UNIFI_INSECURE=true. Run it through `bws run` so the key never touches disk:
    ./bin/tf-env python3 scripts/discover.py [--homebase-switch-mac aa:bb:..]
"""
import argparse
import json
import os
import re
import ssl
import sys
import urllib.request

BUILTIN_ZONES = {"internal", "external", "gateway", "vpn", "hotspot", "dmz"}
PLAN_VLANS = {10: "trusted", 20: "iot", 30: "cameras", 40: "guest"}
CUSTOM_ZONES = {"Trusted": "trusted", "IoT": "iot", "Cameras": "cameras", "Homelab": "homelab"}
SKIP_NETWORK_PURPOSES = {"wan", "remote-user-vpn", "site-vpn", "vpn-client", "vpn-server"}


def get(base, key, path, insecure):
    ctx = ssl.create_default_context()
    if insecure:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(base + path, headers={"X-API-KEY": key, "Accept": "application/json"})
    with urllib.request.urlopen(req, context=ctx, timeout=30) as r:
        body = json.load(r)
    return body["data"] if isinstance(body, dict) and "data" in body else body


def slug(name, used):
    s = re.sub(r"[^a-z0-9]+", "_", (name or "unnamed").lower()).strip("_") or "unnamed"
    if s[0].isdigit():
        s = "n_" + s
    base, i = s, 2
    while s in used:
        s, i = f"{base}_{i}", i + 1
    used.add(s)
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--homebase-switch-mac", help="MAC of the switch the HomeBase plugs into")
    ap.add_argument("--ssid-base", default=os.environ.get("TF_VAR_ssid_base"),
                    help="main SSID name (default: TF_VAR_ssid_base from Bitwarden)")
    ap.add_argument("--homelab-vlan", type=int, default=50)
    ap.add_argument("--haos-match", default=r"^homeassistant", help="regex on client hostname/name")
    ap.add_argument("--lutron-match", default=r"lutron|caseta", help="regex on client hostname/name")
    ap.add_argument("--out-dir", default=os.path.join(os.path.dirname(__file__), ".."))
    a = ap.parse_args()

    api = os.environ.get("UNIFI_API", "").rstrip("/")
    key = os.environ.get("UNIFI_API_KEY")
    site = os.environ.get("UNIFI_SITE", "default")
    insecure = os.environ.get("UNIFI_INSECURE", "").lower() in ("1", "true", "yes")
    if not api or not key:
        sys.exit("UNIFI_API and UNIFI_API_KEY must be set (run via ./bin/tf-env).")

    base = api + "/proxy/network"
    v1 = f"/api/s/{site}"
    v2 = f"/v2/api/site/{site}"

    networks = get(base, key, v1 + "/rest/networkconf", insecure)
    wlans = get(base, key, v1 + "/rest/wlanconf", insecure)
    devices = get(base, key, v1 + "/stat/device", insecure)
    clients = get(base, key, v1 + "/rest/user", insecure)  # known clients, online or not
    try:
        zones = get(base, key, v2 + "/firewall/zone", insecure)
        policies = get(base, key, v2 + "/firewall-policies", insecure)
    except Exception as e:  # ZBF not enabled yet
        print(f"warning: could not read zone-based firewall ({e}); is ZBF enabled?", file=sys.stderr)
        zones, policies = [], []

    vlan_map = dict(PLAN_VLANS)
    vlan_map[a.homelab_vlan] = "homelab"
    if not a.ssid_base:
        sys.exit("Main SSID name unknown: set TF_VAR_ssid_base in Bitwarden (mise run secrets:setup).")
    ssid_map = {a.ssid_base: "home", f"{a.ssid_base}-IoT": "home_iot", f"{a.ssid_base}-Guest": "home_guest"}

    discovered = {"networks": {}, "zones": {}, "wlans": {}, "policies": {}, "network_subnets": {}}
    lan_prefix = None
    existing = []  # (resource_type, name, id, label)
    used = set()
    summary = []

    summary.append("NETWORKS")
    for n in networks:
        purpose = n.get("purpose")
        vlan = n.get("vlan") if n.get("vlan_enabled") else None
        vlan = int(vlan) if vlan not in (None, "") else None
        summary.append(f"  {n['_id']}  {n.get('name')!r:28} purpose={purpose} vlan={vlan} subnet={n.get('ip_subnet')}")
        if purpose in SKIP_NETWORK_PURPOSES:
            continue  # WAN/VPN stay out of tofu entirely
        if lan_prefix is None and not vlan and n.get("ip_subnet") and purpose == "corporate":
            # The untagged LAN (Default): new networks reuse its first two octets.
            lan_prefix = ".".join(n["ip_subnet"].split(".")[:2])
        if vlan in vlan_map and vlan_map[vlan] not in discovered["networks"]:
            discovered["networks"][vlan_map[vlan]] = n["_id"]
            if n.get("ip_subnet"):
                discovered["network_subnets"][vlan_map[vlan]] = n["ip_subnet"]
        else:
            existing.append(("unifi_network", slug(n.get("name"), used), n["_id"], n.get("name")))

    prefix = lan_prefix or "192.168"
    taken = {n.get("ip_subnet", "").rsplit(".", 1)[0] for n in networks if n.get("ip_subnet")}
    for v, k in vlan_map.items():
        if k not in discovered["network_subnets"] and f"{prefix}.{v}" in taken:
            print(f"warning: {prefix}.{v}.0/24 for {k} is already used by another network; set its subnet explicitly", file=sys.stderr)

    summary.append("WLANS")
    for w in wlans:
        summary.append(f"  {w['_id']}  {w.get('name')!r:28} network={w.get('networkconf_id')} enabled={w.get('enabled')} hidden={w.get('hide_ssid')}")
        if w.get("name") in ssid_map:
            discovered["wlans"][ssid_map[w["name"]]] = w["_id"]
        else:
            existing.append(("unifi_wlan", slug(w.get("name"), used), w["_id"], w.get("name")))

    summary.append("ZONES")
    for z in zones:
        zid = z.get("_id") or z.get("id")
        builtin = (z.get("zone_key") or "").lower() in BUILTIN_ZONES or (z.get("name") or "").lower() in BUILTIN_ZONES or z.get("default_zone")
        summary.append(f"  {zid}  {z.get('name')!r:28} builtin={bool(builtin)} networks={z.get('network_ids')}")
        if builtin:
            continue  # looked up by name via data source, never managed
        if z.get("name") in CUSTOM_ZONES:
            discovered["zones"][CUSTOM_ZONES[z["name"]]] = zid
        else:
            existing.append(("unifi_firewall_zone", slug(z.get("name"), used), zid, z.get("name")))

    summary.append("CUSTOM ZONE POLICIES")
    for p in policies:
        if p.get("predefined"):
            continue
        pid = p.get("_id") or p.get("id")
        name = p.get("name") or ""
        summary.append(f"  {pid}  {name!r:40} action={p.get('action')} enabled={p.get('enabled')}")
        if name.startswith("tofu: "):
            discovered["policies"][name[len("tofu: "):]] = pid
        else:
            existing.append(("unifi_firewall_zone_policy", slug(name, used), pid, name))

    summary.append("DEVICES")
    switch_ports = None
    for d in devices:
        summary.append(f"  {d['_id']}  {d.get('name')!r:28} mac={d.get('mac')} model={d.get('model')} type={d.get('type')}")
        if a.homebase_switch_mac and d.get("mac", "").lower() == a.homebase_switch_mac.lower():
            discovered["homebase_switch_id"] = d["_id"]
            switch_ports = {}
            for o in d.get("port_overrides", []):
                entry = {
                    "name": o.get("name"),
                    "native_networkconf_id": o.get("native_networkconf_id"),
                    "forward": o.get("forward"),
                    "port_profile_id": o.get("portconf_id"),
                    "poe_mode": o.get("poe_mode"),
                    "op_mode": o.get("op_mode"),
                    "setting_preference": o.get("setting_preference"),
                    "tagged_vlan_mgmt": o.get("tagged_vlan_mgmt"),
                    "excluded_network_ids": o.get("excluded_networkconf_ids"),
                    "voice_networkconf_id": o.get("voice_networkconf_id"),
                    "aggregate_num_ports": o.get("aggregate_num_ports"),
                }
                switch_ports[str(o["port_idx"])] = {k: v for k, v in entry.items() if v not in (None, "", [])}
    if a.homebase_switch_mac and switch_ports is None:
        sys.exit(f"No device with MAC {a.homebase_switch_mac} found.")

    summary.append("RESERVATION CLIENTS")
    client_macs = {}
    for role, pattern in (("haos", a.haos_match), ("lutron", a.lutron_match)):
        rx = re.compile(pattern, re.I)
        hits = [c for c in clients if rx.search(c.get("hostname") or "") or rx.search(c.get("name") or "")]
        for c in hits:
            summary.append(f"  {role:7} mac={c.get('mac')} hostname={c.get('hostname')!r} name={c.get('name')!r} last_ip={c.get('last_ip')} fixed_ip={c.get('fixed_ip')}")
        if len(hits) == 1:
            client_macs[role] = hits[0]["mac"].lower()
        elif hits:
            print(f"warning: {len(hits)} clients match {role} ({pattern}); set its mac in terraform.tfvars", file=sys.stderr)
        else:
            print(f"warning: no client matches {role} ({pattern}); set its mac in terraform.tfvars", file=sys.stderr)

    out = os.path.abspath(a.out_dir)
    os.makedirs(os.path.join(out, "discovery"), exist_ok=True)
    with open(os.path.join(out, "discovered.auto.tfvars.json"), "w") as f:
        tfvars = {"discovered": discovered}
        if lan_prefix:
            tfvars["lan_prefix"] = lan_prefix
        json.dump(tfvars, f, indent=2)
        f.write("\n")
    with open(os.path.join(out, "existing_imports.tf"), "w") as f:
        f.write("# Generated by scripts/discover.py. Existing controller objects that this\n")
        f.write("# config does not manage, imported read-only (see existing.generated.tf).\n")
        for rtype, name, oid, label in existing:
            f.write(f"\n# {label}\nimport {{\n  to = {rtype}.existing_{name}\n  id = \"{oid}\"\n}}\n")
    with open(os.path.join(out, "clients.auto.tfvars.json"), "w") as f:
        json.dump({"client_macs": client_macs}, f, indent=2)
        f.write("\n")
    if switch_ports is not None:
        with open(os.path.join(out, "switch_ports.auto.tfvars.json"), "w") as f:
            json.dump({"existing_port_overrides": switch_ports}, f, indent=2)
            f.write("\n")
    with open(os.path.join(out, "discovery", "summary.txt"), "w") as f:
        f.write("\n".join(summary) + "\n")

    print("\n".join(summary))
    print(f"\nNew networks use {lan_prefix or '192.168 (default)'}.<VLAN>.0/24; existing ones keep their subnet.")
    print(f"Adopted into managed config: {json.dumps(discovered)}")
    print(f"Reservation MACs: {json.dumps(client_macs)}")
    print(f"Imported read-only: {len(existing)} objects -> existing_imports.tf")


if __name__ == "__main__":
    main()
