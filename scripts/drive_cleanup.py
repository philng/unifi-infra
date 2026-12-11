#!/usr/bin/env python3
"""Delete the Drive backup secrets this repo kept before drive-backup.

    mise run backup:cleanup

After `mise run backup:setup` copied them to drive-backup's own Bitwarden
project, the old copies in this repo's project are leftovers:
UNIFI_BACKUP_PASSWORD, UNIFI_BACKUP_SALT and every RCLONE_CONFIG_* secret.
This deletes them, but only when all of these hold:

* `drive-backup check` passes (sign-in, folder, encrypted round trip);
* the drive-backup project has the same encryption password and salt, so
  every backup already on Drive stays readable;
* you confirm the list of names (values are never printed).

Safe to rerun: with nothing left to delete it says so and stops.
"""
import json
import os
import subprocess
import sys

from secrets_setup import bws

PAIRS = (("UNIFI_BACKUP_PASSWORD", "DRIVE_BACKUP_PASSWORD"), ("UNIFI_BACKUP_SALT", "DRIVE_BACKUP_SALT"))


def leftovers(secrets):
    """Names of the old Drive secrets among this project's secrets."""
    return sorted(k for k in secrets if k in dict(PAIRS) or k.startswith("RCLONE_CONFIG_"))


def drive_value(key):
    r = subprocess.run(["bws-kit", "get", "-n", "-p", os.environ.get("DRIVE_BACKUP_PROJECT") or "drive-backup", key],
                       capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def mismatched(secrets, get=drive_value):
    """Old keys whose value differs from (or is missing in) the drive-backup project."""
    return [old for old, new in PAIRS if old in secrets and get(new) != secrets[old]["value"]]


def main():
    project = os.environ.get("BWS_PROJECT_ID")
    if not os.environ.get("BWS_ACCESS_TOKEN") or not project:
        sys.exit("Set BWS_ACCESS_TOKEN and BWS_PROJECT_ID first (see README, One-time setup).")
    out = subprocess.run(["bws", "secret", "list", project, "--output", "json"], capture_output=True, text=True)
    secrets = {s["key"]: s for s in json.loads(out.stdout or "[]")} if out.returncode == 0 else {}
    old = leftovers(secrets)
    if not old:
        print("Nothing to clean up: no old Drive secrets in this repo's project.")
        return
    print("Checking the Drive backup first (drive-backup check)...")
    if subprocess.run(["drive-backup", "check"]).returncode:
        sys.exit("\nThe Drive backup doesn't work yet, so nothing was deleted. Fix it first "
                 "(README: Off-site backups), then rerun mise run backup:cleanup.")
    bad = mismatched(secrets)
    if bad:
        sys.exit(f"\n{', '.join(bad)} differ from the drive-backup project, so old backups might need them. "
                 "Nothing was deleted. Run mise run backup:setup, or keep them.")
    print(f"\nThe Drive backup works and its keys match. Old copies in this repo's project ({len(old)}):")
    for k in old:
        print(f"  {k}")
    if not sys.stdin.isatty():
        sys.exit("Run this in a terminal to confirm. Nothing was deleted.")
    if input("Delete them? [y/N] ").strip().lower() not in ("y", "yes"):
        print("Nothing was deleted.")
        return
    bws("secret", "delete", *[secrets[k]["id"] for k in old])
    print(f"Deleted {len(old)} secrets.")


if __name__ == "__main__":
    main()
