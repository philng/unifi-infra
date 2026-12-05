#!/usr/bin/env python3
"""Save the AdGuard Home URL and login in Bitwarden Secrets Manager.

    mise run secrets:adguard

Asks for the URL (e.g. http://192.168.50.53), and the username and password
you sign in to AdGuard's web UI with (the password isn't shown), and creates
or replaces ADGUARD_URL, ADGUARD_USERNAME and ADGUARD_PASSWORD. Used by
`mise run dns:check` (read-only). See README, AdGuard Home.
"""
import getpass
import json
import os
import sys

from secrets_setup import bws

NOTES = {
    "ADGUARD_URL": "AdGuard Home web UI URL (dns:check)",
    "ADGUARD_USERNAME": "AdGuard Home login (dns:check)",
    "ADGUARD_PASSWORD": "AdGuard Home password (dns:check)",
}


def main():
    project = os.environ.get("BWS_PROJECT_ID")
    if not os.environ.get("BWS_ACCESS_TOKEN") or not project:
        sys.exit("Set BWS_ACCESS_TOKEN and BWS_PROJECT_ID first (see README, One-time setup).")
    if not sys.stdin.isatty():
        sys.exit("Run this in a terminal: it asks for the URL and login.")
    url = (input("AdGuard URL [http://192.168.50.53]: ").strip() or "http://192.168.50.53").rstrip("/")
    if not url.startswith(("http://", "https://")):
        sys.exit("The URL must start with http:// or https://. Nothing changed.")
    user = input("AdGuard username: ").strip()
    password = getpass.getpass("AdGuard password (not shown): ")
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
    print("\nNext: mise run dns:check")


if __name__ == "__main__":
    main()
