#!/usr/bin/env python3
"""Turn on intrusion prevention (IPS) as configured in var.ips.

    mise run ips
    mise run ips -- --show

The provider's IPS resource can't set it on current firmware (the console
answers its update with IPS still off), so this sets it through the controller
API the way the UniFi app does: it reads the whole setting, changes the mode,
the networks and the categories (with advanced filtering set to "manual",
without which the console ignores them), and writes the whole setting back. Everything
else in it (memory optimization, suppressions you added in the app, fields
newer than this script) is sent back as the console had it.

Idempotent: does nothing when the setting already matches. --show prints the
setting as the console has it, for troubleshooting. Run it after
`mise run apply`, which creates the networks it covers.
"""
import json
import os
import sys
import urllib.error

sys.path.insert(0, os.path.dirname(__file__))
from unifi_api import Client  # noqa: E402

FIELDS = ("ips_mode", "advanced_filtering_preference", "enabled_networks", "enabled_categories")


def wanted_fields(ips, name_to_id):
    """The IPS fields we want, with network names turned into IDs. Raises KeyError for a missing network.

    The console ignores the mode, networks and categories while
    advanced_filtering_preference is "disabled" (what it holds while IPS is
    off), so "manual" goes with them.
    """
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


def updated(current, wanted):
    """current with the wanted fields set, everything else unchanged."""
    body = dict(current)
    body.update(wanted)
    body["key"] = "ips"
    return body


def read_ips(c):
    for s in c.get(c.v1 + "/get/setting/ips"):
        if s.get("key") == "ips":
            return s
    return None


def summary(s):
    return {k: s.get(k) for k in FIELDS}


def write(c, current, body):
    """Write like the UniFi app (PUT rest/setting/ips/<id>), falling back to set/setting/ips."""
    try:
        return c.put(f"{c.v1}/rest/setting/ips/{current['_id']}", body)
    except urllib.error.HTTPError as e:
        print(f"rest/setting/ips answered HTTP {e.code}; trying set/setting/ips", file=sys.stderr)
        return c.put(f"{c.v1}/set/setting/ips", body)


def main():
    show = "--show" in sys.argv[1:]
    exp = json.load(sys.stdin)
    ips = exp.get("ips")
    c = Client()
    current = read_ips(c)
    if current is None:
        sys.exit("The console has no IPS setting. Check that CyberSecure is available on this gateway.")
    if show:
        print(json.dumps(current, indent=2, sort_keys=True))
        return
    if not ips:
        sys.exit("tofu output has no ips: run mise run plan and mise run apply first.")
    if ips["mode"] == "disabled":
        print("ips.mode is disabled: leaving the console's IPS setting alone.")
        return

    name_to_id = {n.get("name"): n["_id"] for n in c.get(c.v1 + "/rest/networkconf")}
    try:
        wanted = wanted_fields(ips, name_to_id)
    except KeyError as e:
        sys.exit(f"Network {e} isn't on the controller yet. Run mise run plan and mise run apply first.")

    change = differences(current, wanted)
    if not change:
        print(f"IPS: {ips['mode']} on {len(ips['networks'])} networks with {len(ips['categories'])} categories. "
              "Nothing to do.")
        return

    resp = write(c, current, updated(current, wanted))
    after = read_ips(c) or {}
    left = differences(after, wanted)
    if left:
        meta = resp.get("meta") if isinstance(resp, dict) else resp
        sys.exit("The console didn't keep the IPS setting.\n"
                 f"  sent:     {json.dumps(summary(updated(current, wanted)))}\n"
                 f"  answered: {json.dumps(meta)}\n"
                 f"  now:      {json.dumps(summary(after))}\n"
                 "Paste this output (and mise run ips -- --show) into the project thread.")
    print(f"IPS: now {ips['mode']} on {', '.join(ips['networks'])} with {len(ips['categories'])} categories.")


if __name__ == "__main__":
    main()
