#!/usr/bin/env python3
"""Make AdGuard Home ask the gateway for local names (<name>.home.arpa).

    mise run adguard:local-dns

The gateway answers the local DNS names this config gives fixed clients.
AdGuard is the first DNS server on every network, so it needs to forward that
domain to the gateway. This adds one upstream rule, [/home.arpa/]<Homelab
gateway>, to AdGuard's upstream DNS servers, keeping the ones you have.
Idempotent: does nothing when the rule is already there. Needs the AdGuard
login in Bitwarden (mise run secrets:adguard).
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from dns_check import adguard_call, adguard_get  # noqa: E402


def wanted_rule(domain, gateway):
    return f"[/{domain}/]{gateway}"


def updated_upstreams(current, domain, gateway):
    """current with any older rule for the domain replaced by ours, or None if nothing changes."""
    rule = wanted_rule(domain, gateway)
    if rule in current:
        return None
    prefix = f"[/{domain}/]"
    return [u for u in current if not u.startswith(prefix)] + [rule]


def main():
    exp = json.load(sys.stdin)
    local = exp.get("local_dns") or {}
    domain, gateway = local.get("domain"), local.get("gateway")
    if not domain or not gateway:
        sys.exit("tofu output has no local_dns: run mise run plan and mise run apply first.")
    current = (adguard_get("/control/dns_info") or {}).get("upstream_dns") or []
    new = updated_upstreams(current, domain, gateway)
    if new is None:
        print(f"AdGuard already forwards {domain} to {gateway}. Nothing to do.")
        return
    adguard_call("POST", "/control/dns_config", {"upstream_dns": new})
    after = (adguard_get("/control/dns_info") or {}).get("upstream_dns") or []
    if wanted_rule(domain, gateway) not in after:
        sys.exit(f"AdGuard didn't keep the rule. Add it by hand under Settings -> DNS settings -> Upstream DNS "
                 f"servers: {wanted_rule(domain, gateway)}")
    print(f"AdGuard now forwards {domain} to {gateway} (your other upstream servers are unchanged).")


if __name__ == "__main__":
    main()
