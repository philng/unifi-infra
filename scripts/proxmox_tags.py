#!/usr/bin/env python3
"""Put Proxmox guests on their VLAN by setting each NIC's VLAN tag.

    mise run proxmox:tags            # shows what it would change, asks first
    mise run proxmox:tags -- --yes   # no questions (also reboots changed guests)
    mise run proxmox:tags -- --default-network none   # leave unassigned guests alone

Guests that share the Proxmox host's switch port can't be moved by switch port
(`mise run devices:assign` skips them). Instead, each guest NIC (VM or container)
gets the VLAN tag of its network, matched by MAC:
  * the network chosen in `mise run devices:assign` (device_assignments), else
  * the network of its DHCP reservation in this config (Home Assistant, AdGuard), else
  * Homelab (--default-network), but only for NICs with no tag yet (or tag 1, or a
    tag no network uses, which all leave it on Default), so a new VM doesn't stay
    on Default next to your UniFi gear. A tag you set by hand for another network
    on an unassigned guest is left alone.
Default means no tag: choose Default in devices:assign to keep a guest there.
The host itself is never changed.

If a guest needs a tag and its bridge isn't VLAN-aware yet, the bridge is made
VLAN-aware first. That briefly reloads the host's networking; the host keeps
its untagged address, and the script waits for the API to come back (with
recovery steps if it doesn't).

Tag changes apply to running guests at once; changed guests are then rebooted
(after asking) so they pick up an address on the new network.

Needs PROXMOX_API_URL and PROXMOX_API_TOKEN in Bitwarden (mise run
secrets:proxmox) and PROXMOX_INSECURE=true for the self-signed certificate.
Safe to rerun: guests already on the right tag are skipped.
"""
import argparse
import ipaddress
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
from unifi_api import Client  # noqa: E402
import move_ports  # noqa: E402

MAC_RX = re.compile(r"(?:^|,)(?:[a-z0-9]+=)?((?:[0-9a-f]{2}:){5}[0-9a-f]{2})(?:,|$)", re.I)
# Bridge settings carried over when making a bridge VLAN-aware. Only keys the update call
# accepts: GET also returns bridge_stp/bridge_fd, which the PUT rejects (Proxmox writes them itself).
BRIDGE_KEYS = ("cidr", "gateway", "cidr6", "gateway6", "bridge_ports", "bridge_vids", "autostart",
               "comments", "mtu")


class Proxmox:
    def __init__(self):
        self.url = os.environ.get("PROXMOX_API_URL", "").rstrip("/")
        token = os.environ.get("PROXMOX_API_TOKEN")
        if not self.url or not token:
            sys.exit("Set PROXMOX_API_URL and PROXMOX_API_TOKEN in Bitwarden first: mise run secrets:proxmox "
                     "(README, Proxmox).")
        if not self.url.endswith("/api2/json"):
            self.url += "/api2/json"
        ctx = ssl.create_default_context()
        if os.environ.get("PROXMOX_INSECURE", "true").lower() in ("1", "true", "yes"):
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        self.ctx = ctx
        self.headers = {"Authorization": f"PVEAPIToken={token}", "Accept": "application/json"}

    def call(self, method, path, data=None, timeout=30):
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        req = urllib.request.Request(self.url + path, data=body, method=method, headers=self.headers)
        try:
            with urllib.request.urlopen(req, context=self.ctx, timeout=timeout) as r:
                return json.load(r).get("data")
        except urllib.error.HTTPError as e:
            sys.exit(f"Proxmox {method} {path}: HTTP {e.code} {e.reason}.{http_error_detail(e)}")

    def get(self, path):
        return self.call("GET", path)


def http_error_detail(e):
    """What to tell the owner about a failed call: Proxmox's per-field errors, or the token hint."""
    if e.code in (401, 403):
        return " Check the token's permissions (README, Proxmox)."
    try:
        errors = (json.loads(e.read() or b"{}") or {}).get("errors") or {}
    except (ValueError, OSError):
        errors = {}
    return "".join(f"\n  {k}: {str(v).strip()}" for k, v in sorted(errors.items()))


def bridge_update(cur):
    """The PUT body that makes the bridge `cur` (from GET) VLAN-aware and keeps the rest."""
    data = {k: cur[k] for k in BRIDGE_KEYS if cur.get(k) not in (None, "")}
    for v in ("", "6"):  # older hosts may report only address/netmask
        if f"cidr{v}" not in data and cur.get(f"address{v}") and cur.get(f"netmask{v}"):
            data[f"address{v}"], data[f"netmask{v}"] = cur[f"address{v}"], cur[f"netmask{v}"]
    data.update(type="bridge", bridge_vlan_aware=1)
    return data


def nic_mac(value):
    m = MAC_RX.search(value)
    return m.group(1).lower() if m else None


def nic_field(value, key):
    m = re.search(rf"(?:^|,){key}=([^,]*)", value)
    return m.group(1) if m else None


def with_fields(value, **fields):
    """The NIC config string with these fields set (None removes a field)."""
    parts = [p for p in value.split(",") if p.split("=", 1)[0] not in fields]
    parts += [f"{k}={v}" for k, v in fields.items() if v is not None]
    return ",".join(parts)


def with_tag(value, tag):
    """The NIC config string with tag set (tag=None removes it)."""
    return with_fields(value, tag=tag)


def lxc_ip_fix(value, gateway, reserved_ip=None):
    """A container's fixed IP doesn't follow it to a new VLAN. Returns the ip/gw fields it
    should have on the network whose gateway is `gateway` (e.g. 192.168.50.1/24): DHCP when
    it has a reservation (DHCP hands that out) or its address isn't on that network. None
    if it's fine: DHCP already, the reserved address, or no gateway known."""
    cur = nic_field(value, "ip")
    if not gateway or not cur or cur in ("dhcp", "manual"):
        return None
    gw = ipaddress.ip_interface(gateway)
    try:
        ip = ipaddress.ip_interface(cur).ip
    except ValueError:
        ip = None
    if reserved_ip and str(ip) == reserved_ip and nic_field(value, "gw") == str(gw.ip):
        return None  # already the reserved address, set by hand
    if reserved_ip or ip not in gw.network:
        return {"ip": "dhcp", "gw": None}  # DHCP hands out the reserved address, if any
    return None


def plan(guests, targets, vlans, bridges, default=None, gateways=None, reserved=None):
    """guests: [{node, kind, vmid, name, status, nics: {netN: str}}]; targets: MAC -> network name;
    vlans: network name -> VLAN id (None = untagged); bridges: (node, name) -> vlan_aware;
    default: network for untagged NICs that have no target (None = leave them alone);
    gateways: network name -> gateway with prefix (e.g. 192.168.50.1/24); reserved: MAC -> IP.
    Containers with a wrong fixed IP are switched to DHCP (which hands out any reservation).
    Returns (nic_changes, bridges_to_enable, notes)."""
    gateways, reserved = gateways or {}, reserved or {}
    changes, enable, notes = [], set(), []
    known = {v for v in vlans.values() if v is not None}
    for g in guests:
        if not g["nics"]:
            notes.append(f"{g['name']}: no network device, skipped")
        for key, value in sorted(g["nics"].items()):
            mac = nic_mac(value)
            have = nic_field(value, "tag")
            have = int(have) if have and have.isdigit() else None
            net, why = targets.get(mac), ""
            # Tag 1, or a tag no network on the controller uses, leaves the guest untagged on the
            # uplink, i.e. on Default: treat it like no tag rather than a deliberate choice.
            stray = have is not None and have not in known
            if not net and default and (have is None or stray):
                net, why = default, " (default for unassigned guests" + (
                    f"; its tag {have} matches no network, so it sat on Default)" if stray else ")")
            if not net:
                if have is not None:
                    notes.append(f"{g['name']} {key}: VLAN tag {have} set by hand and no network chosen for it, "
                                 "left alone (choose one in `mise run devices:assign` to move it)")
                else:
                    notes.append(f"{g['name']} {key}: untagged (Default) and no network chosen for it, left alone")
                continue
            if net not in vlans:
                notes.append(f"{g['name']} {key}: network {net} not found on the controller, skipped")
                continue
            want = vlans[net]
            ip_fix = lxc_ip_fix(value, gateways.get(net), reserved.get(mac)) if g["kind"] == "lxc" else None
            if have == want and not ip_fix:
                notes.append(f"{g['name']} {key}: already on {net}")
                continue
            bridge = nic_field(value, "bridge") or "vmbr0"
            if want is not None and not bridges.get((g["node"], bridge), False):
                enable.add((g["node"], bridge))
            new = with_fields(value, tag=want, **(ip_fix or {}))
            if ip_fix:
                why += f" (fixed IP {nic_field(value, 'ip')} -> {ip_fix['ip']})"
            changes.append({"guest": g, "key": key, "value": new, "net": net, "tag": want,
                            "bridge": bridge, "why": why})
    return changes, sorted(enable), notes


def collect(px):
    guests, bridges = [], {}
    for node in px.get("/nodes"):
        n = node["node"]
        for iface in px.get(f"/nodes/{n}/network") or []:
            if iface.get("type") == "bridge":
                bridges[(n, iface["iface"])] = bool(iface.get("bridge_vlan_aware"))
        for kind in ("qemu", "lxc"):
            for g in px.get(f"/nodes/{n}/{kind}") or []:
                if g.get("template"):
                    continue
                cfg = px.get(f"/nodes/{n}/{kind}/{g['vmid']}/config") or {}
                nics = {k: v for k, v in cfg.items() if re.fullmatch(r"net\d+", k)}
                guests.append({"node": n, "kind": kind, "vmid": g["vmid"], "name": g.get("name") or str(g["vmid"]),
                               "status": g.get("status"), "nics": nics})
    return guests, bridges


def enable_vlan_aware(px, node, bridge):
    cur = px.get(f"/nodes/{node}/network/{bridge}") or {}
    px.call("PUT", f"/nodes/{node}/network/{bridge}", bridge_update(cur))
    print(f"  ...  reloading networking on {node} (the host may drop for a few seconds)")
    try:
        px.call("PUT", f"/nodes/{node}/network", {}, timeout=60)
    except (OSError, SystemExit):
        pass  # the reload can cut this very connection; check below
    for _ in range(20):
        time.sleep(3)
        try:
            ok = px.call("GET", f"/nodes/{node}/network/{bridge}", timeout=5)
        except (OSError, SystemExit):
            continue
        if ok and ok.get("bridge_vlan_aware"):
            print(f"  done  {node} {bridge} is VLAN-aware")
            return
    sys.exit(f"{node} didn't come back with {bridge} VLAN-aware within a minute. On the Proxmox console: "
             f"check /etc/network/interfaces (remove `bridge-vlan-aware yes` from {bridge} to undo) and run "
             "`ifreload -a`. Nothing else was changed.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--yes", action="store_true", help="apply and reboot changed guests without asking")
    ap.add_argument("--default-network", default="Homelab",
                    help="network for untagged guests with no assignment ('none' = leave them alone)")
    a = ap.parse_args()
    exp = json.load(sys.stdin)

    c = Client()
    networks = c.get(c.v1 + "/rest/networkconf")
    vlans, gateways = {}, {}
    for n in networks:
        if n.get("purpose") in ("wan", "vpn-client", "remote-user-vpn", "site-vpn"):
            continue
        vlan = n.get("vlan") if n.get("vlan_enabled") else None
        vlans[n.get("name")] = int(vlan) if vlan not in (None, "") else None
        if n.get("ip_subnet"):
            gateways[n.get("name")] = n["ip_subnet"]
    reserved = {m.lower(): ip for m, ip in (exp.get("reservations") or {}).items()}
    targets = {}
    for mac, ip in (exp.get("reservations") or {}).items():
        name, _ = move_ports.network_for(ip, networks)
        if name:
            targets[mac.lower()] = name
    targets.update(move_ports.assignments(exp))

    px = Proxmox()
    guests, bridges = collect(px)
    default = None if a.default_network.lower() == "none" else a.default_network
    changes, enable, notes = plan(guests, targets, vlans, bridges, default, gateways, reserved)
    nodes = sorted({g["node"] for g in guests})
    print(f"Found {len(guests)} guest(s) on {', '.join(nodes) or 'no nodes'} (templates are skipped).")
    for n in notes:
        print(f"  skip  {n}")
    for node, bridge in enable:
        print(f"  host  {node}: make {bridge} VLAN-aware (networking reloads briefly)")
    for ch in changes:
        g = ch["guest"]
        tag = f"tag {ch['tag']}" if ch["tag"] is not None else "no tag"
        print(f"  tag   {g['name']} ({g['kind']} {g['vmid']}) {ch['key']} -> {ch['net']} ({tag}){ch.get('why', '')}")
    if not changes:
        print("Nothing to change.")
        return
    if not a.yes and not move_ports.confirm("Apply? Those guests lose their connection for a moment."):
        sys.exit("Nothing changed.")

    for node, bridge in enable:
        enable_vlan_aware(px, node, bridge)
    for ch in changes:
        g = ch["guest"]
        px.call("PUT", f"/nodes/{g['node']}/{g['kind']}/{g['vmid']}/config", {ch["key"]: ch["value"]})
        print(f"  done  {g['name']} {ch['key']} -> {ch['net']}")

    running = {(ch["guest"]["node"], ch["guest"]["kind"], ch["guest"]["vmid"]): ch["guest"]["name"]
               for ch in changes if ch["guest"]["status"] == "running"}
    if running and (a.yes or move_ports.confirm("Reboot the changed guests so they get an address on the new "
                                                 "network?")):
        for (node, kind, vmid), name in running.items():
            px.call("POST", f"/nodes/{node}/{kind}/{vmid}/status/reboot", {})
            print(f"  reboot {name}")
    elif running:
        print("Not rebooted: they keep their old address until their DHCP lease renews.")
    print("\nThen run `mise run verify`.")


if __name__ == "__main__":
    main()
