#!/usr/bin/env python3
"""Add a device to fixed_clients by looking it up on the controller.

    mise run fixed:add -- pve
    mise run fixed:add -- files --match nas --host 20

Finds the client whose name or hostname matches (the name you give, or
--match), and writes its fixed_clients line to site.auto.tfvars with its MAC,
its network, and its current last octet as host (or --host). On networks
other than Default the host must be 2-99 (.100 and up is the DHCP pool), so
pass --host for a device that currently has a pool address. A line already
there for the same name is replaced (keeping its label). Only reads the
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


def matching_brace(text, start):
    """Index of the } closing the { at start, skipping strings and # / // comments; None if unbalanced."""
    depth, i = 0, start
    while i < len(text):
        ch = text[i]
        if ch == '"':
            i += 1
            while i < len(text) and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
        elif ch == "#" or text.startswith("//", i):
            nl = text.find("\n", i)
            i = len(text) if nl < 0 else nl
            continue
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return None


def add_line(text, name, line):
    """(new text, "added" | "replaced" | "unchanged") with line in the fixed_clients block.
    Raises ValueError with the reason when the file can't be edited safely."""
    m = re.search(r"(?m)^[ \t]*fixed_clients\s*=\s*\{", text)
    if not m:
        sep = "" if not text or text.endswith("\n") else "\n"
        return f"{text}{sep}\nfixed_clients = {{\n{line}\n}}\n", "added"
    open_at = m.end() - 1
    close = matching_brace(text, open_at)
    if close is None:
        raise ValueError("its fixed_clients block has unbalanced braces")
    body = text[open_at + 1:close]
    entry_rx = re.compile(rf"(?m)^[ \t]*{re.escape(name)}[ \t]*=[ \t]*\{{[^\n]*\}}[ \t]*(#[^\n]*)?$")
    old = entry_rx.search(body)
    if old:
        label = re.search(r'label\s*=\s*"([^"]*)"', old.group(0))
        if label and "label =" not in line:  # keep a label you set
            line = line[:line.rindex("}")].rstrip() + f', label = "{label.group(1)}" }}'
        if re.sub(r"\s*#.*$", "", old.group(0)).strip() == line.strip():
            return text, "unchanged"
        start, end = open_at + 1 + old.start(), open_at + 1 + old.end()
        return text[:start] + line + text[end:], "replaced"
    if re.search(rf"(?m)^[ \t]*{re.escape(name)}[ \t]*=", body):
        raise ValueError(f"{name} is already in fixed_clients, spread over several lines")
    if "\n" not in body:  # fixed_clients = {} or everything on one line
        if body.strip():
            raise ValueError("its fixed_clients block is written on one line")
        return text[:open_at + 1] + "\n" + line + "\n" + text[close:], "added"
    line_start = text.rfind("\n", 0, close) + 1
    if text[line_start:close].strip():  # closing brace shares a line with an entry
        return text[:close] + "\n" + line + "\n" + text[close:], "added"
    return text[:line_start] + line + "\n" + text[line_start:], "added"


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
    try:
        new, status = add_line(text, a.name, line)
    except ValueError as e:
        sys.exit(f"Couldn't edit site.auto.tfvars automatically: {e}. "
                 f"Put this line inside fixed_clients yourself:\n{line}")
    if status == "unchanged":
        print(f"site.auto.tfvars already has the {a.name} line with these details. Nothing to change.\n"
              "Next: mise run plan.")
        return
    with open(SITE, "w") as f:
        f.write(new)
    verb = "Replaced the existing" if status == "replaced" else "Added the"
    written = next(ln for ln in new.splitlines() if re.match(rf"\s*{re.escape(a.name)}\s*=", ln))
    print(f"{verb} {a.name} line in site.auto.tfvars:\n{written}\n\nNext: mise run plan, then mise run apply.")


if __name__ == "__main__":
    main()
