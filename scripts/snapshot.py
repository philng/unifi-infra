#!/usr/bin/env python3
"""Snapshot the controller before an apply. Run automatically by `mise run apply`.

    mise run snapshot -- --note "before moving the Apple TV"
    mise run apply -- "move Apple TV to Trusted"     # the note is passed on to this script

Writes snapshots/<UTC timestamp>-<description>/ (gitignored: it contains Wi-Fi
passwords). The description is your note (as a short slug), or else made up
from what the saved plan changes, e.g. 20261204T190312Z-apply-2add-1chg.
The folder holds:
  note.txt             the full note, git commit and the plan's changes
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
(default "unifibackup"), as <remote>:<name>.tar.gz (readable name on Drive,
encrypted contents). One file instead of one per JSON dump: Drive is slow per
file, not per byte. If that remote isn't configured, or the upload fails, it
warns and carries on: the local snapshot already exists, so a Drive hiccup
shouldn't block a network change. Pass --no-upload to skip it.

Old local snapshots hold Wi-Fi passwords in plain text, so after each snapshot
only the newest $UNIFI_SNAPSHOT_KEEP (default 5) are kept on this machine. An
older one is deleted only once its archive is on the encrypted remote; one
that isn't stays, and the script says so. 0 keeps everything.

Only the backup request is a POST; it creates a backup file on the console and
changes no configuration. If the .unf backup can't be made the script fails,
so apply does not run, unless you pass --allow-no-unf (the JSON is still saved).
"""
import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
from unifi_api import Client  # noqa: E402


ROOT = os.path.join(os.path.dirname(__file__), "..")


def slug(text, limit=48):
    """A short, filename-safe description: lowercase words joined by '-'."""
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:limit].rstrip("-")


def plan_changes(plan_json):
    """{'add': [...], 'change': [...], 'replace': [...], 'destroy': [...]} from `tofu show -json`."""
    out = {"add": [], "change": [], "replace": [], "destroy": []}
    for rc in plan_json.get("resource_changes") or []:
        actions = rc.get("change", {}).get("actions") or []
        kind = ("replace" if "create" in actions and "delete" in actions else
                "add" if "create" in actions else "destroy" if "delete" in actions else
                "change" if "update" in actions else None)
        if kind:
            out[kind].append(rc.get("address"))
    return out


def read_plan(path):
    """The saved plan's changes, or None if there's no plan or tofu can't read it."""
    if not path or not os.path.exists(path) or not shutil.which("tofu"):
        return None
    try:
        r = subprocess.run(["tofu", "show", "-json", path], capture_output=True, text=True, timeout=120)
        return plan_changes(json.loads(r.stdout)) if r.returncode == 0 else None
    except (subprocess.TimeoutExpired, ValueError):
        return None


def describe(note, changes, applying=False):
    """The name's description: the note if given, else what the plan changes."""
    if note and slug(note):
        return slug(note)
    if changes is None:
        return "apply" if applying else "manual"
    counts = [f"{len(changes[k])}{short}" for k, short in
              (("add", "add"), ("change", "chg"), ("replace", "repl"), ("destroy", "del")) if changes[k]]
    return "-".join(["apply"] + (counts or ["nochange"]))


def git(*args):
    try:
        r = subprocess.run(["git", *args], capture_output=True, text=True, cwd=ROOT, timeout=10)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def note_text(stamp, note, changes, applying=False):
    lines = [f"Snapshot {stamp}", f"Note: {note or '(none)'}",
             f"Commit: {git('rev-parse', '--short', 'HEAD') or '?'} {git('log', '-1', '--format=%s')}".rstrip()]
    if changes is None:
        lines.append("Plan: couldn't read tfplan" if applying else
                     "Plan: none (taken by `mise run snapshot`, not before an apply)")
    else:
        lines.append("Plan: " + ", ".join(f"{len(v)} to {k}" for k, v in changes.items()))
        lines += [f"  {k:8} {a}" for k, v in changes.items() for a in v]
    return "\n".join(lines) + "\n"


SNAPSHOT_DIR = re.compile(r"^\d{8}T\d{6}Z-")


def remote_name():
    return os.environ.get("UNIFI_BACKUP_REMOTE", "unifibackup").rstrip(":")


def remote_ready(remote):
    """True if rclone is installed and the remote is configured."""
    if not shutil.which("rclone"):
        return False
    remotes = subprocess.run(["rclone", "listremotes"], capture_output=True, text=True).stdout.split()
    return f"{remote}:" in remotes


def upload(folder, name):
    remote = remote_name()
    if not shutil.which("rclone"):
        print("warning: rclone not installed (mise install); snapshot NOT uploaded", file=sys.stderr)
        return
    if not remote_ready(remote):
        print(f"warning: rclone remote '{remote}:' not configured (see README, Off-site backups); "
              "snapshot NOT uploaded", file=sys.stderr)
        return
    dest = f"{remote}:{name}.tar.gz"
    with tempfile.TemporaryDirectory() as tmp:
        archive = os.path.join(tmp, f"{name}.tar.gz")
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(folder, arcname=name)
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


def prune_plan(local, uploaded, keep):
    """(delete, kept_not_uploaded): local snapshot folders past the newest `keep`
    whose archive is on the remote, and those that stay because it isn't."""
    if keep <= 0:
        return [], []
    old = sorted((n for n in local if SNAPSHOT_DIR.match(n)), reverse=True)[keep:]
    return ([n for n in old if f"{n}.tar.gz" in uploaded],
            [n for n in old if f"{n}.tar.gz" not in uploaded])


def prune(out_dir, keep):
    """Delete old local snapshots that are safely on the encrypted remote."""
    if keep <= 0 or not os.path.isdir(out_dir):
        return
    local = [n for n in os.listdir(out_dir) if os.path.isdir(os.path.join(out_dir, n))]
    if len([n for n in local if SNAPSHOT_DIR.match(n)]) <= keep:
        return
    remote = remote_name()
    if not remote_ready(remote):
        print(f"note: old local snapshots kept: remote '{remote}:' isn't set up to check they're backed up",
              file=sys.stderr)
        return
    try:
        r = subprocess.run(["rclone", "lsf", f"{remote}:", "--files-only", "--max-depth", "1"],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)
    except subprocess.TimeoutExpired:
        r = None
    if r is None or r.returncode != 0:
        print("note: old local snapshots kept: couldn't list the remote", file=sys.stderr)
        return
    delete, stay = prune_plan(local, set(r.stdout.split()), keep)
    for n in delete:
        shutil.rmtree(os.path.join(out_dir, n))
    if delete:
        print(f"  removed {len(delete)} old local snapshot(s), kept the newest {keep} (all are on {remote}:)")
    if stay:
        print(f"note: {len(stay)} old local snapshot(s) kept because they aren't on {remote}: yet: "
              + ", ".join(stay), file=sys.stderr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--allow-no-unf", action="store_true", help="continue if the .unf backup fails")
    ap.add_argument("--no-upload", action="store_true", help="don't upload to the rclone remote")
    ap.add_argument("--out-dir", default=os.path.join(ROOT, "snapshots"))
    ap.add_argument("--note", default="", help="what this snapshot is for; becomes part of its name")
    ap.add_argument("--plan", help="saved plan to describe (apply passes tfplan)")
    ap.add_argument("--keep", type=int, default=int(os.environ.get("UNIFI_SNAPSHOT_KEEP", "5")),
                    help="local snapshots to keep; older ones on the remote are deleted (0 keeps all)")
    a = ap.parse_args()

    c = Client()
    v1, v2 = c.v1, c.v2

    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    changes = read_plan(a.plan)
    name = f"{stamp}-{describe(a.note, changes, applying=bool(a.plan))}"
    out = os.path.abspath(os.path.join(a.out_dir, name))
    os.makedirs(out, mode=0o700, exist_ok=True)
    with open(os.path.join(out, "note.txt"), "w") as f:
        f.write(note_text(stamp, a.note, changes, applying=bool(a.plan)))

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
    for dump, (path, shape) in dumps.items():
        try:
            data = c.get(path)
        except Exception as e:  # e.g. ZBF endpoints before migration
            print(f"warning: {dump}: {e}", file=sys.stderr)
            continue
        with open(os.path.join(out, f"{dump}.json"), "w") as f:
            json.dump(shape(data) if shape else data, f, indent=2, sort_keys=True)
        print(f"  saved {dump}.json")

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
        upload(out, name)
    prune(os.path.abspath(a.out_dir), a.keep)
    if not unf_ok:
        msg = ("No .unf backup. Download one in the UniFi app (Settings > Control Plane > Backups > "
               "Download) into that folder, then rerun with --allow-no-unf.")
        if not a.allow_no_unf:
            sys.exit(msg)
        print(msg, file=sys.stderr)


if __name__ == "__main__":
    main()
