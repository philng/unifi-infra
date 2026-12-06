#!/usr/bin/env python3
"""Make AdGuard Home ask the gateway for local names (<name>.home.arpa).

    mise run adguard:local-dns

The gateway answers the local DNS names this config gives fixed clients, and
short names with no dot in them (like `unifi` for the console, or a device's
hostname). AdGuard is the first DNS server on every network, so it needs to
pass both to the gateway. This adds two upstream rules, [/home.arpa/]<Homelab
gateway> and [//]<Homelab gateway> (AdGuard's syntax for names with no dot),
to AdGuard's upstream DNS servers, keeping the ones you have.
Idempotent: does nothing when the rules are already there. Needs the AdGuard
login in Bitwarden (mise run secrets:adguard).
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from dns_check import adguard_call, adguard_get  # noqa: E402


def wanted_rules(domain, gateway):
    return [f"[/{domain}/]{gateway}", f"[//]{gateway}"]


def updated_upstreams(current, domain, gateway):
    """current with any older rules for the domain or short names replaced by ours, or None if nothing changes."""
    rules = wanted_rules(domain, gateway)
    if all(r in current for r in rules):
        return None
    prefixes = (f"[/{domain}/]", "[//]")
    return [u for u in current if not u.startswith(prefixes)] + rules


def main():
    exp = json.load(sys.stdin)
    local = exp.get("local_dns") or {}
    domain, gateway = local.get("domain"), local.get("gateway")
    if not domain or not gateway:
        sys.exit("tofu output has no local_dns: run mise run plan and mise run apply first.")
    current = (adguard_get("/control/dns_info") or {}).get("upstream_dns") or []
    new = updated_upstreams(current, domain, gateway)
    if new is None:
        print(f"AdGuard already forwards {domain} and short names to {gateway}. Nothing to do.")
        return
    adguard_call("POST", "/control/dns_config", {"upstream_dns": new})
    after = (adguard_get("/control/dns_info") or {}).get("upstream_dns") or []
    missing = [r for r in wanted_rules(domain, gateway) if r not in after]
    if missing:
        sys.exit("AdGuard didn't keep the rules. Add them by hand under Settings -> DNS settings -> Upstream DNS "
                 "servers, one per line: " + "  ".join(missing))
    print(f"AdGuard now forwards {domain} and short names to {gateway} (your other upstream servers are unchanged).")


if __name__ == "__main__":
    main()
