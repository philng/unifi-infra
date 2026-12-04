#!/usr/bin/env python3
"""Save the Proxmox API URL and token in Bitwarden Secrets Manager.

    mise run secrets:proxmox

Asks for the URL (e.g. https://<proxmox-host>:8006) and the API token in
the form user@realm!tokenid=secret (the secret part isn't shown), and creates
or replaces PROXMOX_API_URL, PROXMOX_API_TOKEN and PROXMOX_INSECURE.
Used by `mise run proxmox:tags`. See README, Proxmox.
"""
import getpass
import json
import os
import re
import sys

from secrets_setup import bws

NOTES = {
    "PROXMOX_API_URL": "Proxmox API URL (proxmox:tags)",
    "PROXMOX_API_TOKEN": "Proxmox API token user@realm!id=secret (proxmox:tags)",
    "PROXMOX_INSECURE": "Skip TLS verification for Proxmox's self-signed certificate",
}


def valid_token(t):
    return bool(re.fullmatch(r"[^@\s]+@[^!\s]+![^=\s]+=[0-9a-fA-F-]{36}", t))


def main():
    project = os.environ.get("BWS_PROJECT_ID")
    if not os.environ.get("BWS_ACCESS_TOKEN") or not project:
        sys.exit("Set BWS_ACCESS_TOKEN and BWS_PROJECT_ID first (see README, One-time setup).")
    if not sys.stdin.isatty():
        sys.exit("Run this in a terminal: it asks for the URL and token.")
    url = input("Proxmox URL (e.g. https://<host>:8006): ").strip().rstrip("/")
    if not url.startswith("https://"):
        sys.exit("The URL must start with https://. Nothing changed.")
    token_id = input("Token ID (user@realm!tokenid, e.g. root@pam!unifi-infra): ").strip()
    secret = getpass.getpass("Token secret (not shown): ").strip()
    token = f"{token_id}={secret}"
    if not valid_token(token):
        sys.exit("That doesn't look like a Proxmox API token (user@realm!id plus a UUID secret). Nothing changed.")
    insecure = (input("Proxmox uses its self-signed certificate? (true/false) [true]: ").strip() or "true").lower()

    existing = {s["key"]: s for s in json.loads(bws("secret", "list", project, "--output", "json"))}
    for key, value in (("PROXMOX_API_URL", url), ("PROXMOX_API_TOKEN", token), ("PROXMOX_INSECURE", insecure)):
        if key in existing:
            bws("secret", "edit", existing[key]["id"], "--value", value, "--output", "none")
            print(f"{key} updated")
        else:
            bws("secret", "create", key, value, project, "--note", NOTES[key], "--output", "none")
            print(f"{key} created")
    print("\nNext: mise run proxmox:tags")


if __name__ == "__main__":
    main()
