#!/usr/bin/env python3
"""List every connected device, suggest a network for each, and move them.

    mise run devices:assign             # new devices only; saved choices are reused
    mise run devices:assign -- --all    # go through every device again

For each connected client it shows the name, vendor, current network and
whether it is wired, plus a suggested network (from this config's
reservations, then the name and vendor: cameras -> Cameras, smart-home gear and
TVs -> IoT, devices your phone controls (Apple TV, HomePod, WiiM, Sonos,
Chromecast, smart locks, Speediance) -> Trusted, servers and VMs -> Homelab, phones and laptops ->
Trusted, UniFi gear stays on Default, anything unknown -> IoT). Press Enter to accept
or type another network.

Choices are saved in device_assignments.auto.tfvars.json (gitignored, backed
up with the other site files), so reruns only ask about new devices and
`mise run verify` can check them.

Then it shows what it would change and asks first:
  * wired devices: their switch port's native network is set, with the same
    safety rules everywhere (no uplinks, shared ports, the port this computer
    is on);
  * Wi-Fi devices can't be moved per device, so it tells you which Wi-Fi (or
    IoT key) to rejoin them with.
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
from unifi_api import Client  # noqa: E402
import move_ports  # noqa: E402

FILE = "device_assignments.auto.tfvars.json"
NETWORKS = ["Trusted", "IoT", "Cameras", "Guest", "Homelab", "Default"]
SHORT = {"t": "Trusted", "i": "IoT", "c": "Cameras", "g": "Guest", "h": "Homelab", "d": "Default"}

# First match wins. Matched against "name hostname vendor", lowercase.
RULES = [
    ("Default", r"ubiquiti|unifi|\bu6\b|\bu7\b|\busw\b|\bucg\b"),
    # Phones and laptops before vendor rules, so "Philips-iPhone" isn't a Philips Hue.
    # Devices you control from a phone app at home go here too (Apple TV, HomePod, WiiM,
    # Sonos, Chromecast, smart locks, Speediance): AirPlay, Cast, UPnP and their apps need
    # them to reach your phone (and use discovery the mDNS reflector doesn't carry), which
    # the IoT -> Trusted block stops. Locks come before cameras: Eufy and Ring make both.
    ("Trusted", r"iphone|ipad|macbook|imac|pixel|galaxy|android|laptop|thinkpad|surface|apple ?tv|appletv|homepod"
                r"|wiim|linkplay|sonos|chromecast|\block\b|smart ?lock|deadbolt|\blatch\b|speediance|gym ?monster"),
    ("Cameras", r"camera|\bcam\b|doorbell|eufy|homebase|arlo|wyze|reolink|hikvision|dahua|amcrest|blink|\bring\b"),
    ("Homelab", r"proxmox|\bpve|truenas|\bnas\b|synology|qnap|server|docker|k3s|k8s|raspberry|\bpi\b|ubuntu|debian"
                r"|unraid|homelab|\bvm\b|adguard|pi-?hole"),
    ("IoT", r"lutron|caseta|\bhue\b|signify|philips|tp-?link|kasa|tapo|shelly|espressif|tuya|roku"
            r"|google home|\bnest\b|echo|amazon|ecobee|lifx|wemo|belkin|myq|chamberlain|tv\b|television|vizio|samsung tv"
            r"|lg ?electronics|printer|epson|brother|canon|homeassistant|home assistant|smartthings|switchbot|meross"
            r"|govee|wiz|tesla|rachio|august|yale|nanoleaf|ikea|tradfri|xiaomi|roborock|irobot|roomba"),
    ("Trusted", r"iphone|ipad|macbook|imac|\bmac\b|apple|pixel|galaxy|android|laptop|desktop|\bpc\b|windows|surface"
                r"|dell|lenovo|thinkpad|\bhp\b|framework|intel|microsoft|watch"),
]

# Wi-Fi: how a device gets onto each network.
def wifi_hint(net, ssid):
    return {
        "Trusted": f"rejoin Wi-Fi `{ssid}`",
        "IoT": f"rejoin `{ssid}-IoT` with the IoT password (TF_VAR_wifi_passphrase_iot)",
        "Cameras": f"rejoin `{ssid}-IoT` with the Cameras key (WIFI_PPSK_CAMERAS)",
        "Guest": f"rejoin `{ssid}-Guest`",
    }.get(net, f"{net} has no Wi-Fi: plug it in (or tag the VM) instead")


def suggest(client, reserved_net=None, vm_host=False):
    """(network, reason) for a client."""
    if reserved_net:
        return reserved_net, "reservation in this config"
    if vm_host:
        return "Default", "Proxmox host: stays on Default, its guests get VLAN tags"
    text = " ".join(str(client.get(k) or "") for k in ("name", "hostname", "oui")).lower()
    for net, rx in RULES:
        if re.search(rx, text):
            return net, "name/vendor"
    return "IoT", "unknown, safest guess"


def parse_choice(answer, default):
    a = (answer or "").strip().lower()
    if not a:
        return default
    if a in ("s", "skip", "-"):
        return None
    if a in SHORT:
        return SHORT[a]
    return next((n for n in NETWORKS if n.lower() == a), "invalid")


def load(path):
    try:
        with open(path) as f:
            return json.load(f).get("device_assignments", {})
    except (OSError, ValueError):
        return {}


def save(path, assignments):
    with open(path, "w") as f:
        json.dump({"device_assignments": dict(sorted(assignments.items()))}, f, indent=2)
        f.write("\n")


def label(c):
    return c.get("name") or c.get("hostname") or c.get("mac")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="ask again about devices that already have a choice")
    ap.add_argument("--yes", action="store_true", help="apply without the final question")
    a = ap.parse_args()
    exp = json.load(sys.stdin)
    ssid = os.environ.get("TF_VAR_ssid_base", "<SSID>")

    c = Client()
    networks = c.get(c.v1 + "/rest/networkconf")
    net_ids = {n.get("name"): n["_id"] for n in networks}
    net_names = {v: k for k, v in net_ids.items()}
    clients = sorted(c.get(c.v1 + "/stat/sta"), key=lambda x: (not x.get("is_wired"), label(x).lower()))
    devices = c.get(c.v1 + "/stat/device")
    reserved = {}
    for mac, ip in (exp.get("reservations") or {}).items():
        name, _ = move_ports.network_for(ip, networks)
        if name:
            reserved[mac.lower()] = name

    hosts = move_ports.vm_hosts(clients)
    saved = load(FILE)
    assignments = dict(saved)
    print(f"{len(clients)} connected devices. Enter = suggestion, or t/i/c/g/h/d "
          "(Trusted/IoT/Cameras/Guest/Homelab/Default), s = skip.\n")
    for cl in clients:
        mac = cl.get("mac", "").lower()
        current = net_names.get(cl.get("network_id")) or cl.get("network") or "?"
        if mac in saved and not a.all:
            continue
        sug, why = suggest(cl, reserved.get(mac), mac in hosts)
        default = saved.get(mac, sug)
        where = "wired" if cl.get("is_wired") else f"Wi-Fi {cl.get('essid') or ''}".strip()
        print(f"{label(cl)}  [{cl.get('mac', '').lower()}, {cl.get('oui') or 'unknown vendor'}, {where}, now {current}]")
        while True:
            answer = move_ports.ask(f"  -> {default} ({why if default == sug else 'saved'}): ")
            if answer is None:
                sys.exit("No terminal to ask on. Run this in a terminal.")
            choice = parse_choice(answer, default)
            if choice != "invalid":
                break
            print("  Type t, i, c, g, h, d, s or a network name.")
        if choice:
            assignments[mac] = choice
    if assignments != saved:
        save(FILE, assignments)
        print(f"\nSaved {len(assignments)} choices to {FILE}.")

    # What to change: assigned devices that are connected and not on their network yet.
    by_mac = {cl.get("mac", "").lower(): cl for cl in clients}
    wired, wifi = {}, []
    for mac, net in sorted(assignments.items()):
        cl = by_mac.get(mac)
        if not cl or net not in net_ids:
            continue
        if net_names.get(cl.get("network_id")) == net:
            continue
        if cl.get("is_wired"):
            wired[mac] = (net, net_ids[net])
        else:
            wifi.append(f"  wifi  {label(cl)}: {wifi_hint(net, ssid)}")
    changes, notes = move_ports.plan_targets(wired, clients, devices, move_ports.own_ip(os.environ.get("UNIFI_API", "")))
    print()
    for n in notes:
        print(f"  skip  {n}")
    for line in wifi:
        print(line)
    for dev, port, net, _, lbl in changes:
        print(f"  move  {lbl}: {dev.get('name') or dev.get('mac')} port {port} -> native network {net}")
    if not changes:
        print("No switch ports to change." + (" Rejoin the Wi-Fi devices above by hand." if wifi else ""))
        if any("proxmox:tags" in n for n in notes):
            print("Guests on a Proxmox host's port: run `mise run proxmox:tags` to tag them.")
        return
    if not a.yes and not move_ports.confirm("Change these ports? Those devices drop off for a moment."):
        sys.exit("No ports changed (your choices are saved).")
    move_ports.apply_changes(c, changes)
    if any("proxmox:tags" in n for n in notes):
        print("Guests on a Proxmox host's port: run `mise run proxmox:tags` to tag them.")


if __name__ == "__main__":
    main()
