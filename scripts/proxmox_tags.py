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
  * Homelab (--default-network), but only for NICs with no tag yet, so a new VM
    doesn't stay on Default next to your UniFi gear. A tag you set by hand on an
    unassigned guest is left alone.
Default means no tag: choose Default in devices:assign to keep a guest there.

Guests carrying the Proxmox tag `tofu` are created by the proxmox-infra repo,
which sets their VLAN tag itself (guest_vlans in its lan.yml). They are never
changed here: if the network chosen for one here differs from its tag, that's
reported as a conflict to fix in proxmox-infra (README, Proxmox).
The host is never changed either: if a bridge isn't VLAN-aware, the guests on
it are skipped and the host's network is left to proxmox-infra.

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
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
from unifi_api import Client  # noqa: E402
import move_ports  # noqa: E402

MAC_RX = re.compile(r"(?:^|,)(?:[a-z0-9]+=)?((?:[0-9a-f]{2}:){5}[0-9a-f]{2})(?:,|$)", re.I)
# Proxmox guest tag that proxmox-infra puts on every guest it creates (and owns the VLAN tag of).
MANAGED_TAG = "tofu"
LAN_YML = "ansible/inventory/group_vars/all/lan.yml"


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


def managed(guest_tags):
    """True if the guest's Proxmox tags (e.g. "tofu;web") mark it as created by proxmox-infra."""
    return MANAGED_TAG in re.split(r"[;, ]+", (guest_tags or "").strip().lower())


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
    Guests with g["managed"] (proxmox-infra's) are never changed; a network chosen here that
    differs from their tag is a conflict. NICs on a bridge that isn't VLAN-aware are skipped.
    Returns (nic_changes, conflicts, notes)."""
    gateways, reserved = gateways or {}, reserved or {}
    changes, conflicts, notes = [], [], []
    for g in guests:
        if not g["nics"]:
            notes.append(f"{g['name']}: no network device, skipped")
        for key, value in sorted(g["nics"].items()):
            mac = nic_mac(value)
            have = nic_field(value, "tag")
            have = int(have) if have and have.isdigit() else None
            net, why = targets.get(mac), ""
            if g.get("managed"):
                tag = f"VLAN tag {have}" if have is not None else "no VLAN tag"
                if net and net in vlans and vlans[net] != have:
                    want = f"tag {vlans[net]}" if vlans[net] is not None else "no tag"
                    conflicts.append(f"{g['name']} {key}: chosen here for {net} ({want}), but proxmox-infra gives it "
                                     f"{tag}. Change one side: guest_vlans in proxmox-infra's {LAN_YML}, "
                                     "or its network in `mise run devices:assign`")
                elif net:
                    notes.append(f"{g['name']} {key}: already on {net} (set by proxmox-infra)")
                else:
                    notes.append(f"{g['name']} {key}: created by proxmox-infra, which sets its {tag}; left alone")
                continue
            if not net and default and have is None:
                net, why = default, " (default for unassigned guests)"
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
                notes.append(f"{g['name']} {key}: needs {net}, but {bridge} on {g['node']} isn't VLAN-aware. The "
                             "host's network belongs to proxmox-infra (its docs/NETWORK.md); left alone")
                continue
            new = with_fields(value, tag=want, **(ip_fix or {}))
            if ip_fix:
                why += f" (fixed IP {nic_field(value, 'ip')} -> {ip_fix['ip']})"
            changes.append({"guest": g, "key": key, "value": new, "net": net, "tag": want,
                            "bridge": bridge, "why": why})
    return changes, conflicts, notes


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
                               "status": g.get("status"), "nics": nics,
                               "managed": managed(cfg.get("tags") or g.get("tags"))})
    return guests, bridges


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
    changes, conflicts, notes = plan(guests, targets, vlans, bridges, default, gateways, reserved)
    nodes = sorted({g["node"] for g in guests})
    print(f"Found {len(guests)} guest(s) on {', '.join(nodes) or 'no nodes'} (templates are skipped).")
    for n in notes:
        print(f"  skip  {n}")
    for c in conflicts:
        print(f"  CONFLICT {c}")
    for ch in changes:
        g = ch["guest"]
        tag = f"tag {ch['tag']}" if ch["tag"] is not None else "no tag"
        print(f"  tag   {g['name']} ({g['kind']} {g['vmid']}) {ch['key']} -> {ch['net']} ({tag}){ch.get('why', '')}")
    if not changes:
        print("Nothing to change.")
        sys.exit(1 if conflicts else 0)
    if not a.yes and not move_ports.confirm("Apply? Those guests lose their connection for a moment."):
        sys.exit("Nothing changed.")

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
    if conflicts:
        sys.exit(f"{len(conflicts)} conflict(s) with proxmox-infra above: nothing was changed for those guests.")


if __name__ == "__main__":
    main()
