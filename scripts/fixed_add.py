#!/usr/bin/env python3
"""Add a device to fixed_clients by looking it up on the controller.

    mise run fixed:add -- dangerface
    mise run fixed:add -- files --match nas --host 20

Finds the client whose name or hostname matches (the name you give, or
--match), and writes its fixed_clients line to site.auto.tfvars with its MAC,
its network, and its current last octet as host (or --host). On networks
other than Default the host must be 2-99 (.100 and up is the DHCP pool), so
pass --host for a device that currently has a pool address. Only reads the
controller. Then run mise run plan and mise run apply. README, Fixed
addresses and names.
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
from unifi_api import Client  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
SITE = os.path.join(ROOT, "site.auto.tfvars")
NETWORK_KEYS = {"Trusted": "trusted", "IoT": "iot", "Cameras": "cameras", "Guest": "guest",
                "Homelab": "homelab", "Default": "default"}


def find(clients, pattern):
    rx = re.compile(pattern, re.I)
    return [c for c in clients if rx.search(c.get("name") or "") or rx.search(c.get("hostname") or "")]


def entry(name, network, host, mac, label=None):
    extra = f', label = "{label}"' if label else ""
    return f'  {name} = {{ network = "{network}", host = {host}, mac = "{mac.lower()}"{extra} }}'


def add_line(text, name, line):
    """text with line added to its fixed_clients block (or a new block), or None if it can't be done safely."""
    if re.search(rf"(?m)^\s*{re.escape(name)}\s*=", text):
        return None  # already there (or the name is used for something else)
    m = re.search(r"(?m)^fixed_clients\s*=\s*\{[^\n]*\n", text)
    if not m:
        sep = "" if not text or text.endswith("\n") else "\n"
        return f"{text}{sep}\nfixed_clients = {{\n{line}\n}}\n"
    close = re.compile(r"(?m)^\}\s*$").search(text, m.end())
    if not close:
        return None
    return text[:close.start()] + line + "\n" + text[close.start():]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name", help="DNS name to give it (<name>.home.arpa); also the default search")
    ap.add_argument("--match", help="regex on the client's name or hostname (default: the name)")
    ap.add_argument("--host", type=int, help="last octet to use (default: its current one)")
    ap.add_argument("--label", help="name shown in the UniFi app")
    a = ap.parse_args()
    if not re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?", a.name):
        sys.exit("The name must be a DNS label: lowercase letters, digits and -.")

    c = Client()
    nets = {n["_id"]: n.get("name") for n in c.get(c.v1 + "/rest/networkconf")}
    online = c.get(c.v1 + "/stat/sta")
    hits = find(online, a.match or rf"^{re.escape(a.name)}(\.|$)")
    if len(hits) != 1:
        names = ", ".join(sorted({x.get("name") or x.get("hostname") or x.get("mac") for x in hits})) or "none"
        sys.exit(f"{len(hits)} connected devices match ({names}). Use --match with a more specific pattern.")
    cl = hits[0]
    net_name = nets.get(cl.get("network_id")) or cl.get("network")
    network = NETWORK_KEYS.get(net_name)
    if not network:
        sys.exit(f"{cl.get('name') or cl.get('hostname')} is on {net_name}, which this config doesn't manage.")
    host = a.host or int((cl.get("ip") or "0.0.0.0").rsplit(".", 1)[1])
    limit = 254 if network == "default" else 99
    if not 2 <= host <= limit:
        sys.exit(f"Its address ends in .{host}, inside the DHCP pool. Pick a free one from 10 to 49: "
                 f"mise run fixed:add -- {a.name} --host <n>")
    line = entry(a.name, network, host, cl["mac"], a.label)
    try:
        with open(SITE) as f:
            text = f.read()
    except FileNotFoundError:
        text = ""
    new = add_line(text, a.name, line)
    if new is None:
        sys.exit(f"Couldn't add it to site.auto.tfvars automatically ({a.name} may already be there). "
                 f"Add this line inside fixed_clients yourself:\n{line}")
    with open(SITE, "w") as f:
        f.write(new)
    print(f"Added to site.auto.tfvars:\n{line}\n\nNext: mise run plan, then mise run apply.")


if __name__ == "__main__":
    main()
