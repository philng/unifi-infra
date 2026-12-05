#!/usr/bin/env python3
"""Find devices that aren't using AdGuard Home for DNS (read-only).

    mise run dns:check

Compares the devices connected right now (UniFi client list) on the networks
whose DHCP hands out AdGuard (Trusted, IoT, Cameras, Guest, Homelab) with the
clients in AdGuard's statistics (its stats window, 24 hours by default).
A connected device that sent AdGuard few or no queries is probably:
  * using the gateway, the second DNS server DHCP hands out (some devices
    use it even while AdGuard is up),
  * hard-coded to a public DNS server (Chromecasts and some TVs use 8.8.8.8),
  * using DNS over HTTPS (some browsers and apps), or
  * just quiet (a sensor that rarely looks anything up), or new.
AdGuard can't see queries that skip it, so this can only point at devices,
not prove where their queries went.

Needs ADGUARD_URL, ADGUARD_USERNAME and ADGUARD_PASSWORD in Bitwarden
(mise run secrets:adguard). It only reads from AdGuard and the controller.
"""
import argparse
import base64
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
from unifi_api import Client  # noqa: E402


def base_url(url):
    """scheme://host[:port] from what was saved, so a copied link like .../login.html still works."""
    u = urllib.parse.urlparse((url or "").strip())
    return f"{u.scheme}://{u.netloc}" if u.scheme and u.netloc else (url or "").rstrip("/")


class AdGuard:
    """AdGuard Home API client. Tries HTTP basic auth first, then a session login
    (/control/login), which some versions and reverse proxies need instead."""

    def __init__(self):
        self.url = base_url(os.environ.get("ADGUARD_URL"))
        self.user, self.password = os.environ.get("ADGUARD_USERNAME"), os.environ.get("ADGUARD_PASSWORD")
        if not self.url or not self.user or not self.password:
            sys.exit("Set the AdGuard login in Bitwarden first: mise run secrets:adguard (README, AdGuard Home).")
        ctx = ssl.create_default_context()
        if os.environ.get("ADGUARD_INSECURE", "true").lower() in ("1", "true", "yes"):
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        self.ctx = ctx
        auth = base64.b64encode(f"{self.user}:{self.password}".encode()).decode()
        self.headers = {"Authorization": f"Basic {auth}", "Accept": "application/json",
                        "Content-Type": "application/json"}
        self.cookie = None

    def _open(self, method, path, data=None):
        headers = dict(self.headers)
        if self.cookie:
            headers.pop("Authorization", None)
            headers["Cookie"] = self.cookie
        body = json.dumps(data).encode() if data is not None else None
        req = urllib.request.Request(self.url + path, data=body, method=method, headers=headers)
        return urllib.request.urlopen(req, context=self.ctx, timeout=30)

    def login(self):
        """Session login; True if AdGuard accepted the username and password."""
        try:
            with self._open("POST", "/control/login", {"name": self.user, "password": self.password}) as r:
                cookies = [c.split(";", 1)[0] for c in r.headers.get_all("Set-Cookie") or []]
        except urllib.error.HTTPError:
            return False
        self.cookie = "; ".join(cookies) or None
        return bool(self.cookie)

    def call(self, method, path, data=None):
        for attempt in (1, 2):
            try:
                with self._open(method, path, data) as r:
                    raw = r.read()
                    return json.loads(raw) if raw.strip() else None
            except urllib.error.HTTPError as e:
                if e.code in (401, 403) and attempt == 1 and not self.cookie and self.login():
                    continue
                hint = (f" AdGuard at {self.url} rejected the login for user {self.user!r}: check that you can sign "
                        "in to its web UI with the same username and password, then rerun mise run "
                        "secrets:adguard (pick that item, or add -- --manual).") if e.code in (401, 403) else ""
                sys.exit(f"AdGuard {method} {path}: HTTP {e.code} {e.reason}.{hint}")
            except (urllib.error.URLError, OSError) as e:
                sys.exit(f"AdGuard at {self.url} isn't reachable: {e}. Is ADGUARD_URL right (mise run secrets:adguard)?")


_client = None


def adguard_call(method, path, data=None):
    global _client
    _client = _client or AdGuard()
    return _client.call(method, path, data)


def adguard_get(path):
    return adguard_call("GET", path)


def query_counts(stats):
    """{client IP or name: queries} from AdGuard's /control/stats top_clients."""
    out = {}
    for entry in stats.get("top_clients") or []:
        for client, count in entry.items():
            out[client] = out.get(client, 0) + int(count)
    return out


def report(clients, counts, networks, skip_ips=(), quiet_below=10):
    """(rows, suspects). A row is (network, name, ip, queries); suspects sent fewer than quiet_below."""
    rows = []
    for c in clients:
        net, ip = c.get("network"), c.get("ip")
        if net not in networks or not ip or ip in skip_ips:
            continue
        name = c.get("name") or c.get("hostname") or c.get("mac")
        n = counts.get(ip, 0)
        for key in (c.get("name"), c.get("hostname"), c.get("mac")):
            n = max(n, counts.get(key or "", 0))
        rows.append((net, name, ip, n))
    rows.sort(key=lambda r: (r[0], r[3], str(r[1]).lower()))
    return rows, [r for r in rows if r[3] < quiet_below]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="list every device, not only the quiet ones")
    ap.add_argument("--quiet-below", type=int, default=10, help="flag devices with fewer queries than this")
    a = ap.parse_args()
    exp = json.load(sys.stdin)
    networks = set(exp.get("networks") or {})

    c = Client()
    names = {n["_id"]: n.get("name") for n in c.get(c.v1 + "/rest/networkconf")}
    clients = [dict(cl, network=names.get(cl.get("network_id")) or cl.get("network"))
               for cl in c.get(c.v1 + "/stat/sta")]
    counts = query_counts(adguard_get("/control/stats"))
    adguard_host = urllib.parse.urlparse(base_url(os.environ.get("ADGUARD_URL"))).hostname
    rows, suspects = report(clients, counts, networks, skip_ips={adguard_host}, quiet_below=a.quiet_below)

    print(f"{len(rows)} devices connected on networks that use AdGuard; "
          f"AdGuard saw {len(counts)} clients in its stats window.\n")
    for net, name, ip, n in (rows if a.all else suspects):
        print(f"  {net:8} {ip:15} {n:6} queries  {name}")
    if not a.all:
        print(f"\n{len(suspects)} with fewer than {a.quiet_below} queries"
              + (" (above)." if suspects else ". Everything connected is using AdGuard."))
    if suspects:
        print("They may be using the gateway (the fallback DNS server), a hard-coded public DNS server or DNS "
              "over HTTPS, or may just be quiet. Restarting one makes it pick up DNS from DHCP again; "
              "if it still doesn't show up, it ignores DHCP's DNS. README, AdGuard Home.")


if __name__ == "__main__":
    main()
