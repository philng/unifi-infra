#!/usr/bin/env python3
"""Snapshot the controller before an apply. Run automatically by `mise run apply`.

Writes snapshots/<UTC timestamp>/ (gitignored: it contains Wi-Fi passwords):
  controller.unf       full UniFi Network backup, restorable from the UI
  networks.json        networkconf
  wlans.json           wlanconf
  zones.json           firewall zones
  policies.json        firewall zone policies
  port_profiles.json   portconf
  devices.json         per-device port overrides
  reservations.json    clients with fixed IPs
  settings.json        site settings (mDNS, etc.)

Then the folder is packed into one archive and uploaded to an rclone crypt
remote (Google Drive, encrypted client-side) named by $UNIFI_BACKUP_REMOTE
(default "unifibackup"), as <remote>:<timestamp>.tar.gz. One file instead of
one per JSON dump: Drive is slow per file, not per byte. If that remote isn't configured, or the upload fails,
it warns and carries on: the local snapshot already exists, so a Drive hiccup
shouldn't block a network change. Pass --no-upload to skip it.

Only the backup request is a POST; it creates a backup file on the console and
changes no configuration. If the .unf backup can't be made the script fails,
so apply does not run, unless you pass --allow-no-unf (the JSON is still saved).
"""
import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
from unifi_api import Client  # noqa: E402


def upload(folder, stamp):
    remote = os.environ.get("UNIFI_BACKUP_REMOTE", "unifibackup").rstrip(":")
    if not shutil.which("rclone"):
        print("warning: rclone not installed (mise install); snapshot NOT uploaded", file=sys.stderr)
        return
    remotes = subprocess.run(["rclone", "listremotes"], capture_output=True, text=True).stdout.split()
    if f"{remote}:" not in remotes:
        print(f"warning: rclone remote '{remote}:' not configured (see README, Off-site backups); "
              "snapshot NOT uploaded", file=sys.stderr)
        return
    dest = f"{remote}:{stamp}.tar.gz"
    with tempfile.TemporaryDirectory() as tmp:
        archive = os.path.join(tmp, f"{stamp}.tar.gz")
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(folder, arcname=stamp)
        limit = int(os.environ.get("UNIFI_BACKUP_TIMEOUT", "300"))
        try:
            r = subprocess.run(["rclone", "copyto", archive, dest], stdin=subprocess.DEVNULL, timeout=limit)
        except subprocess.TimeoutExpired:
            print(f"warning: upload to {dest} took over {limit}s and was stopped; local copy kept "
                  "(diagnose: mise run backup:check)", file=sys.stderr)
            return
    if r.returncode == 0:
        print(f"  uploaded to {dest} (encrypted)")
    else:
        print(f"warning: upload to {dest} failed (rclone exit {r.returncode}); local copy kept", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--allow-no-unf", action="store_true", help="continue if the .unf backup fails")
    ap.add_argument("--no-upload", action="store_true", help="don't upload to the rclone remote")
    ap.add_argument("--out-dir", default=os.path.join(os.path.dirname(__file__), "..", "snapshots"))
    a = ap.parse_args()

    c = Client()
    v1, v2 = c.v1, c.v2

    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = os.path.abspath(os.path.join(a.out_dir, stamp))
    os.makedirs(out, mode=0o700, exist_ok=True)

    dumps = {
        "networks": (v1 + "/rest/networkconf", None),
        "wlans": (v1 + "/rest/wlanconf", None),
        "port_profiles": (v1 + "/rest/portconf", None),
        "settings": (v1 + "/get/setting", None),
        "reservations": (v1 + "/rest/user", lambda us: [u for u in us if u.get("use_fixedip")]),
        "devices": (v1 + "/stat/device", lambda ds: [
            {k: d.get(k) for k in ("_id", "name", "mac", "model", "port_overrides")} for d in ds]),
        "zones": (v2 + "/firewall/zone", None),
        "policies": (v2 + "/firewall-policies", None),
    }
    for name, (path, shape) in dumps.items():
        try:
            data = c.get(path)
        except Exception as e:  # e.g. ZBF endpoints before migration
            print(f"warning: {name}: {e}", file=sys.stderr)
            continue
        with open(os.path.join(out, f"{name}.json"), "w") as f:
            json.dump(shape(data) if shape else data, f, indent=2, sort_keys=True)
        print(f"  saved {name}.json")

    unf_ok = False
    try:
        url = c.post(v1 + "/cmd/backup", {"cmd": "backup", "days": 0})["data"][0]["url"]
        c.download(url, os.path.join(out, "controller.unf"))
        unf_ok = os.path.getsize(os.path.join(out, "controller.unf")) > 0
        print("  saved controller.unf")
    except Exception as e:
        print(f"warning: .unf backup failed: {e}", file=sys.stderr)

    print(f"\nSnapshot: {out}")
    if not a.no_upload:
        upload(out, stamp)
    if not unf_ok:
        msg = ("No .unf backup. Download one in the UniFi app (Settings > Control Plane > Backups > "
               "Download) into that folder, then rerun with --allow-no-unf.")
        if not a.allow_no_unf:
            sys.exit(msg)
        print(msg, file=sys.stderr)


if __name__ == "__main__":
    main()
