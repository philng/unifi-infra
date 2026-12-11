#!/usr/bin/env python3
"""Switch the Drive backups to your own Google OAuth client.

    mise run secrets:drive-client

Asks for the client ID and client secret (the secret is not echoed), saves
them in Bitwarden Secrets Manager as RCLONE_CONFIG_GDRIVE_CLIENT_ID and
RCLONE_CONFIG_GDRIVE_CLIENT_SECRET (creating or replacing them), then signs
in to Drive again with that client (`rclone authorize` opens a browser) and
replaces RCLONE_CONFIG_GDRIVE_TOKEN, because a sign-in only works with the
client that made it. Rerun it any time to change the client.

    mise run secrets:drive-signin

Signs in to Drive again when the saved sign-in has expired or was revoked
(rclone: "invalid_grant"), with whichever client the backups already use
(your own if its ID and secret are in Bitwarden, else rclone's built-in one),
and replaces only RCLONE_CONFIG_GDRIVE_TOKEN.

Values are never printed. Like secrets:setup, they are passed to `bws` as
arguments. See README, Off-site backups, "If Drive is slow".
"""
import getpass
import json
import os
import shutil
import sys

from secrets_setup import DRIVE_REMOTE, bws, drive_token

PREFIX = f"RCLONE_CONFIG_{DRIVE_REMOTE}_"
NOTES = {
    "CLIENT_ID": "Your own Google OAuth client ID (rclone Drive remote)",
    "CLIENT_SECRET": "Your own Google OAuth client secret (rclone Drive remote)",
    "TOKEN": "rclone Drive OAuth token",
}
CHECK_MARKER = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"),
                            "unifi-infra", "backup-check.ok")


def prompt(label, secret=False):
    while True:
        v = (getpass.getpass(label) if secret else input(label)).strip()
        if v:
            return v


def looks_like_client_id(v):
    return v.endswith(".apps.googleusercontent.com")


def clear_check():
    try:
        os.remove(CHECK_MARKER)  # the old Drive check no longer applies
    except OSError:
        pass


def put(existing, project, key, value):
    """Create the secret, or replace its value if it exists. Returns 'created'/'updated'."""
    s = existing.get(key)
    if s:
        bws("secret", "edit", s["id"], "--value", value, "--output", "none")
        return "updated"
    bws("secret", "create", key, value, project, "--note", NOTES[key[len(PREFIX):]], "--output", "none")
    return "created"


def signin(existing, project):
    """Replace only the Drive token, signing in with the client already in use."""
    cid = (existing.get(PREFIX + "CLIENT_ID") or {}).get("value")
    secret = (existing.get(PREFIX + "CLIENT_SECRET") or {}).get("value")
    if bool(cid) != bool(secret):
        sys.exit("Only one of the client ID and secret is in Bitwarden: run `mise run secrets:drive-client`.")
    print(f"Signing in with {'your own Google app' if cid else 'rclone' + chr(39) + 's built-in app'}.")
    token = drive_token(cid, secret, rerun="mise run secrets:drive-signin")
    return f"{PREFIX}TOKEN {put(existing, project, PREFIX + 'TOKEN', token)}"


def main():
    project = os.environ.get("BWS_PROJECT_ID")
    if not os.environ.get("BWS_ACCESS_TOKEN") or not project:
        sys.exit("Set BWS_ACCESS_TOKEN and BWS_PROJECT_ID first (see README, One-time setup).")
    for tool in ("bws", "rclone"):
        if not shutil.which(tool):
            sys.exit(f"{tool} not found: run `mise install`.")
    if not sys.stdin.isatty():
        sys.exit("Run this in a terminal: it opens a browser to sign in.")

    if sys.argv[1:] == ["--signin"]:
        existing = {s["key"]: s for s in json.loads(bws("secret", "list", project, "--output", "json"))}
        result = signin(existing, project)
        clear_check()
        print("\n" + result + "\n\nNext: run `mise run backup:check`.")
        return

    print("Paste the values from Google Cloud console → Google Auth Platform → Clients (Desktop app).")
    client_id = prompt("Client ID: ")
    if not looks_like_client_id(client_id):
        sys.exit("That doesn't look like a client ID (it ends in .apps.googleusercontent.com). Nothing changed.")
    client_secret = prompt("Client secret (not shown): ", secret=True)

    # Sign in first, so a cancelled sign-in leaves Bitwarden exactly as it was.
    token = drive_token(client_id, client_secret, rerun="mise run secrets:drive-client")

    existing = {s["key"]: s for s in json.loads(bws("secret", "list", project, "--output", "json"))}
    results = [f"{PREFIX}{k} {put(existing, project, PREFIX + k, v)}"
               for k, v in (("CLIENT_ID", client_id), ("CLIENT_SECRET", client_secret), ("TOKEN", token))]
    clear_check()
    print("\n" + "\n".join(results))
    print("\nNext: run `mise run backup:check`.")


if __name__ == "__main__":
    main()
