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

Then the folder is uploaded to an rclone crypt remote (Google Drive, encrypted
client-side) named by $UNIFI_BACKUP_REMOTE (default "unifibackup"), into
<remote>:<timestamp>/. If that remote isn't configured, or the upload fails,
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
import ssl
import subprocess
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
from discover import get  # noqa: E402


def ctx(insecure):
    c = ssl.create_default_context()
    if insecure:
        c.check_hostname, c.verify_mode = False, ssl.CERT_NONE
    return c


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
    dest = f"{remote}:{stamp}"
    r = subprocess.run(["rclone", "copy", folder, dest, "--stats-one-line", "-q"])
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

    api = os.environ.get("UNIFI_API", "").rstrip("/")
    key = os.environ.get("UNIFI_API_KEY")
    site = os.environ.get("UNIFI_SITE", "default")
    insecure = os.environ.get("UNIFI_INSECURE", "").lower() in ("1", "true", "yes")
    if not api or not key:
        sys.exit("UNIFI_API and UNIFI_API_KEY must be set (run via mise/bws).")
    base, v1, v2 = api + "/proxy/network", f"/api/s/{site}", f"/v2/api/site/{site}"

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
            data = get(base, key, path, insecure)
        except Exception as e:  # e.g. ZBF endpoints before migration
            print(f"warning: {name}: {e}", file=sys.stderr)
            continue
        with open(os.path.join(out, f"{name}.json"), "w") as f:
            json.dump(shape(data) if shape else data, f, indent=2, sort_keys=True)
        print(f"  saved {name}.json")

    unf_ok = False
    try:
        req = urllib.request.Request(
            base + v1 + "/cmd/backup",
            data=json.dumps({"cmd": "backup", "days": 0}).encode(),
            headers={"X-API-KEY": key, "Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, context=ctx(insecure), timeout=300) as r:
            url = json.load(r)["data"][0]["url"]
        dl = urllib.request.Request(base + url, headers={"X-API-KEY": key})
        with urllib.request.urlopen(dl, context=ctx(insecure), timeout=300) as r, open(os.path.join(out, "controller.unf"), "wb") as f:
            f.write(r.read())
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
