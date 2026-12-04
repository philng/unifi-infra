#!/usr/bin/env python3
"""Move wired devices with a DHCP reservation onto their network's VLAN.

    mise run ports:move            # shows what it would change, asks first
    mise run ports:move -- --yes   # no question

For each reservation in this config (Home Assistant, the Caséta bridge), it
looks the device up in the controller's client list. If the device is wired,
the client list says which switch and port it is on, so you don't have to find
the port. It then sets that port's native network to the reservation's
network (e.g. IoT), like *Port Manager → port → Native VLAN* in the UniFi app.

Safe to rerun. It never touches:
  * a port the device isn't wired to directly (Wi-Fi, offline, unknown port),
  * an uplink port, or a port with more than one client on it (another switch,
    or a Proxmox host whose VMs share the port: tag the VM instead),
  * the port the machine running this script is on,
  * a port that is already on the right network.
Other port settings and other ports' overrides are kept. The device loses its
connection for a moment and gets its reserved address when it reconnects
(power-cycle it if it doesn't).
"""
import argparse
import ipaddress
import json
import os
import socket
import sys
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(__file__))
from unifi_api import Client  # noqa: E402


PROXMOX_OUI = "bc:24:11:"  # MAC prefix Proxmox gives new VM and container NICs


def vm_hosts(clients):
    """MACs of wired clients that share a switch port with Proxmox guests: the Proxmox host(s).
    The host stays on Default (its port carries every guest VLAN); guests move by VLAN tag."""
    ports = {(c.get("sw_mac"), c.get("sw_port")) for c in clients
             if c.get("is_wired") and c.get("mac", "").lower().startswith(PROXMOX_OUI)}
    return {c.get("mac", "").lower() for c in clients
            if c.get("is_wired") and (c.get("sw_mac"), c.get("sw_port")) in ports
            and not c.get("mac", "").lower().startswith(PROXMOX_OUI)}


ASSIGNMENTS_FILE = os.path.join(os.path.dirname(__file__), "..", "device_assignments.auto.tfvars.json")


def assignments(exp, path=ASSIGNMENTS_FILE):
    """MAC -> network chosen in devices:assign. Read from its file, which is current as soon as
    devices:assign saves it; `tofu output` only catches up after the next apply."""
    try:
        with open(path) as f:
            saved = json.load(f).get("device_assignments") or {}
    except (OSError, ValueError):
        saved = exp.get("device_assignments") or {}
    return {m.lower(): n for m, n in saved.items()}


def network_for(ip, networks):
    """The (name, id) of the LAN network whose subnet contains ip."""
    for n in networks:
        if n.get("purpose") in ("wan", "vpn-client", "remote-user-vpn", "site-vpn") or not n.get("ip_subnet"):
            continue
        if ipaddress.ip_address(ip) in ipaddress.ip_network(n["ip_subnet"], strict=False):
            return n.get("name"), n["_id"]
    return None, None


def own_ip(controller_url):
    """This machine's address on the path to the controller."""
    host = urlparse(controller_url).hostname
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((host, 443))
            return s.getsockname()[0]
    except OSError:
        return None


def plan(reservations, clients, devices, networks, admin_ip):
    """Returns (changes, notes) for reservations (MAC -> reserved IP)."""
    targets = {}
    notes = []
    for mac, ip in sorted(reservations.items()):
        name, nid = network_for(ip, networks)
        if nid:
            targets[mac] = (name, nid)
        else:
            notes.append(f"{mac}: no network contains {ip}, skipped")
    changes, more = plan_targets(targets, clients, devices, admin_ip)
    return changes, notes + more


def plan_targets(targets, clients, devices, admin_ip):
    """targets: MAC -> (network name, network id). Returns (changes, notes).
    A change is (device, port_idx, net_name, net_id, label)."""
    by_mac = {c.get("mac", "").lower(): c for c in clients}
    dev_by_mac = {d.get("mac", "").lower(): d for d in devices}
    port_users = {}
    for c in clients:
        if c.get("is_wired") and c.get("sw_mac") and c.get("sw_port") is not None:
            port_users.setdefault((c["sw_mac"].lower(), c["sw_port"]), []).append(c)
    admin = next((c for c in clients if admin_ip and c.get("ip") == admin_ip), None)
    admin_port = (admin.get("sw_mac", "").lower(), admin.get("sw_port")) if admin and admin.get("is_wired") else None

    changes, notes = [], []
    for mac, (net_name, net_id) in sorted(targets.items()):
        c = by_mac.get(mac.lower())
        label = (c or {}).get("name") or (c or {}).get("hostname") or mac
        if not c:
            notes.append(f"{label}: not connected right now, skipped (rerun when it is)")
            continue
        if not c.get("is_wired"):
            notes.append(f"{label}: on Wi-Fi, nothing to do for ports")
            continue
        key = (c.get("sw_mac", "").lower(), c.get("sw_port"))
        dev = dev_by_mac.get(key[0])
        if not dev or key[1] is None:
            notes.append(f"{label}: switch port unknown, skipped")
            continue
        where = f"{dev.get('name') or key[0]} port {key[1]}"
        port = next((p for p in dev.get("port_table", []) if p.get("port_idx") == key[1]), {})
        override = next((o for o in dev.get("port_overrides", []) if o.get("port_idx") == key[1]), {})
        if port.get("is_uplink") or port.get("uplink"):
            notes.append(f"{label}: {where} is an uplink, skipped")
        elif len(port_users.get(key, [])) > 1:
            notes.append(f"{label}: {where} has {len(port_users[key])} clients (another switch or a VM host), "
                         "skipped. For a Proxmox guest, run `mise run proxmox:tags` instead")
        elif admin_port == key:
            notes.append(f"{label}: {where} is the port this computer is on, skipped")
        elif override.get("native_networkconf_id") == net_id:
            notes.append(f"{label}: {where} already on {net_name}")
        else:
            changes.append((dev, key[1], net_name, net_id, label))
    return changes, notes


def with_override(dev, port_idx, net_id, label):
    """The device's port_overrides with this port set to net_id (others untouched)."""
    overrides = [dict(o) for o in dev.get("port_overrides", [])]
    o = next((o for o in overrides if o.get("port_idx") == port_idx), None)
    if o is None:
        o = {"port_idx": port_idx}
        overrides.append(o)
    o.update(native_networkconf_id=net_id, forward="native", setting_preference="manual")
    o.pop("portconf_id", None)  # a port profile would override the native network
    o.setdefault("name", label)
    return overrides


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--yes", action="store_true", help="apply without asking")
    a = ap.parse_args()
    exp = json.load(sys.stdin)
    reservations = exp.get("reservations") or {}
    if not reservations:
        sys.exit("No reservations at this stage (they come with stage 4). Nothing to move.")

    c = Client()
    networks = c.get(c.v1 + "/rest/networkconf")
    changes, notes = plan(reservations, c.get(c.v1 + "/stat/sta"), c.get(c.v1 + "/stat/device"),
                          networks, own_ip(os.environ.get("UNIFI_API", "")))
    for n in notes:
        print(f"  skip  {n}")
    for dev, port, net, _, label in changes:
        print(f"  move  {label}: {dev.get('name') or dev.get('mac')} port {port} -> native network {net}")
    if not changes:
        print("Nothing to change.")
        return
    if not a.yes and not confirm("Apply? The device(s) drop off for a moment."):
        sys.exit("Nothing changed.")
    apply_changes(c, changes)


def ask(prompt):
    """Read an answer from the terminal (stdin may be a pipe). None if there is no terminal."""
    try:
        with open("/dev/tty") as tty:
            print(prompt, end="", flush=True)
            return tty.readline().strip()
    except OSError:
        return None


def confirm(question):
    answer = ask(f"{question} [y/N] ")
    if answer is None:
        sys.exit("No terminal to ask on: rerun with --yes to apply.")
    return answer.lower().startswith("y")


def apply_changes(c, changes):
    # Several ports on one switch: apply them one after another on fresh device data.
    for dev, port, net, net_id, label in changes:
        fresh = next((d for d in c.get(c.v1 + "/stat/device") if d["_id"] == dev["_id"]), dev)
        c.put(f"{c.v1}/rest/device/{dev['_id']}", {"port_overrides": with_override(fresh, port, net_id, label)})
        print(f"  done  {label} -> {net}")
    print("\nPower-cycle any device that doesn't pick up its new address within a minute, "
          "then run `mise run verify`.")


if __name__ == "__main__":
    main()
