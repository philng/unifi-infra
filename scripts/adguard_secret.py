#!/usr/bin/env python3
"""Save the AdGuard Home URL and login in Bitwarden Secrets Manager.

    mise run secrets:adguard
    mise run secrets:adguard -- --search "ad guard"   # other vault search term
    mise run secrets:adguard -- --manual              # type them in instead

By default it copies the login from your personal Bitwarden vault: it finds
login items matching "adguard" (asks which one if there are several), and
takes the username, password and, if the item has one, the URL. It logs in
to or unlocks the vault with the pinned `bw` CLI if needed, like
secrets:escrow. If nothing matches, it asks you to type them. The password is
never printed. Creates or replaces ADGUARD_URL, ADGUARD_USERNAME and
ADGUARD_PASSWORD. Used by `mise run dns:check` and `mise run
adguard:local-dns`. See README, AdGuard Home.
"""
import argparse
import getpass
import json
import os
import shutil
import sys

from secrets_setup import bws

NOTES = {
    "ADGUARD_URL": "AdGuard Home web UI URL (dns:check, adguard:local-dns)",
    "ADGUARD_USERNAME": "AdGuard Home login (dns:check, adguard:local-dns)",
    "ADGUARD_PASSWORD": "AdGuard Home password (dns:check, adguard:local-dns)",
}
DEFAULT_URL = "http://192.168.50.53"


def logins(items):
    """Vault login items that have a username and password: [(name, username, password, url or None)]."""
    out = []
    for it in items:
        login = it.get("login") or {}
        if it.get("type") != 1 or not login.get("username") or not login.get("password"):
            continue
        url = next((u.get("uri") for u in login.get("uris") or []
                    if (u.get("uri") or "").startswith(("http://", "https://"))), None)
        out.append((it.get("name") or "(unnamed)", login["username"], login["password"], url and url.rstrip("/")))
    return out


def from_vault(search):
    """(url or None, username, password) from the personal vault, or None if nothing usable matches."""
    if not shutil.which("bw"):
        print("bw not found (mise install); type the login instead.")
        return None
    from secrets_escrow import Bw
    bw = Bw()
    bw.session()
    bw.run("sync")
    found = logins(json.loads(bw.run("list", "items", "--search", search)))
    if not found:
        print(f'No login with a username and password matches "{search}" in your vault; type it instead.')
        return None
    if len(found) == 1:
        pick = found[0]
    else:
        print(f'Several logins match "{search}":')
        for i, (name, user, _, url) in enumerate(found, 1):
            print(f"  {i}. {name}  ({user}{', ' + url if url else ''})")
        answer = input(f"Which one? [1-{len(found)}]: ").strip()
        if not answer.isdigit() or not 1 <= int(answer) <= len(found):
            sys.exit("No valid choice. Nothing changed.")
        pick = found[int(answer) - 1]
    name, user, password, url = pick
    print(f'Using "{name}" ({user}) from your vault.')
    return url, user, password


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--search", default="adguard", help="vault search term (default: adguard)")
    ap.add_argument("--manual", action="store_true", help="type the URL and login instead of using the vault")
    a = ap.parse_args()
    project = os.environ.get("BWS_PROJECT_ID")
    if not os.environ.get("BWS_ACCESS_TOKEN") or not project:
        sys.exit("Set BWS_ACCESS_TOKEN and BWS_PROJECT_ID first (see README, One-time setup).")
    if not sys.stdin.isatty():
        sys.exit("Run this in a terminal: it may ask for your vault login or the AdGuard login.")

    found = None if a.manual else from_vault(a.search)
    url, user, password = found or (None, None, None)
    if not url:
        url = (input(f"AdGuard URL [{DEFAULT_URL}]: ").strip() or DEFAULT_URL).rstrip("/")
    if not user:
        user = input("AdGuard username: ").strip()
        password = getpass.getpass("AdGuard password (not shown): ")
    if not url.startswith(("http://", "https://")):
        sys.exit("The URL must start with http:// or https://. Nothing changed.")
    if not user or not password:
        sys.exit("Username and password are both needed. Nothing changed.")

    existing = {s["key"]: s for s in json.loads(bws("secret", "list", project, "--output", "json"))}
    for key, value in (("ADGUARD_URL", url), ("ADGUARD_USERNAME", user), ("ADGUARD_PASSWORD", password)):
        if key in existing:
            bws("secret", "edit", existing[key]["id"], "--value", value, "--output", "none")
            print(f"{key} updated")
        else:
            bws("secret", "create", key, value, project, "--note", NOTES[key], "--output", "none")
            print(f"{key} created")
    print("\nNext: mise run adguard:local-dns, then mise run dns:check")


if __name__ == "__main__":
    main()
