#!/usr/bin/env python3
"""Copy the recovery keys from Bitwarden Secrets Manager into your personal
Bitwarden vault, as one secure note ("unifi-infra recovery keys").

Why: if the Secrets Manager project (or its machine account) were ever lost,
these keys are the only way to read the encrypted OpenTofu state and the
encrypted Drive backups.

* Reads the keys with `bws` (BWS_ACCESS_TOKEN / BWS_PROJECT_ID, see bin/bws-creds).
* Writes them with the Bitwarden password manager CLI `bw`. If `bw` isn't
  logged in or is locked, it asks you to log in / unlock interactively. Your
  master password is never stored; the session key lives only in this process.
* Idempotent: creates the note, updates it if a value changed, otherwise
  leaves it alone. Secret values are never printed.
* Values go to `bw` on stdin, never as command-line arguments.

Self-hosted or EU vault: run `bw config server <url>` once beforehand.
"""
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys

NOTE_NAME = "unifi-infra recovery keys"
KEYS = ("TF_VAR_state_passphrase", "UNIFI_BACKUP_PASSWORD", "UNIFI_BACKUP_SALT")
NOTE_TEXT = (
    "Recovery keys for the unifi-infra repo, copied from Bitwarden Secrets Manager "
    "by `mise run secrets:escrow`.\n"
    "TF_VAR_state_passphrase decrypts the OpenTofu state. UNIFI_BACKUP_PASSWORD and "
    "UNIFI_BACKUP_SALT decrypt the Drive backups (rclone crypt password and salt).\n"
    "If the Secrets Manager project is lost, recreate these secrets there with the "
    "same values (README: One-time setup)."
)
MARKER = os.path.join(os.path.expanduser("~"), ".config", "unifi-infra", "escrow.sha256")
SECURE_NOTE, HIDDEN_FIELD = 2, 1


def read_keys(project):
    out = subprocess.run(["bws", "secret", "list", project, "--output", "json"],
                         capture_output=True, text=True, check=True).stdout
    found = {s["key"]: s.get("value") for s in json.loads(out)}
    missing = [k for k in KEYS if not found.get(k)]
    if missing:
        sys.exit(f"Not in Secrets Manager yet: {', '.join(missing)}. Run `mise run secrets:setup` first.")
    return {k: found[k] for k in KEYS}


def fingerprint(values):
    """Hash of what the note should hold, so callers can tell if escrow is current."""
    return hashlib.sha256(json.dumps([NOTE_NAME, NOTE_TEXT, values], sort_keys=True).encode()).hexdigest()


def escrow_current(values):
    try:
        with open(MARKER) as f:
            return f.read().strip() == fingerprint(values)
    except OSError:
        return False


def remember(values):
    os.makedirs(os.path.dirname(MARKER), mode=0o700, exist_ok=True)
    with open(MARKER, "w") as f:
        f.write(fingerprint(values) + "\n")


def desired_fields(values):
    return [{"name": k, "value": v, "type": HIDDEN_FIELD, "linkedId": None} for k, v in values.items()]


def find_note(items):
    notes = [i for i in items if i.get("name") == NOTE_NAME and i.get("type") == SECURE_NOTE]
    if len(notes) > 1:
        sys.exit(f'Found {len(notes)} notes named "{NOTE_NAME}" in your vault; delete the extras and rerun.')
    return notes[0] if notes else None


def up_to_date(item, values):
    have = {f.get("name"): f.get("value") for f in item.get("fields") or []}
    return item.get("notes") == NOTE_TEXT and all(have.get(k) == v for k, v in values.items())


def updated(item, values):
    """The existing note with our fields set; other fields the user added are kept."""
    item = dict(item)
    others = [f for f in item.get("fields") or [] if f.get("name") not in values]
    item["fields"] = others + desired_fields(values)
    item["notes"] = NOTE_TEXT
    return item


def new_item(template, values):
    item = dict(template)
    item.update(type=SECURE_NOTE, name=NOTE_NAME, notes=NOTE_TEXT, secureNote={"type": 0},
                fields=desired_fields(values), login=None, card=None, identity=None)
    return item


class Bw:
    def __init__(self):
        self.env = dict(os.environ)

    def run(self, *args, stdin=None):
        r = subprocess.run(["bw", *args], input=stdin, stdout=subprocess.PIPE, text=True, env=self.env)
        if r.returncode:
            sys.exit(f"`bw {args[0]}` failed (exit {r.returncode}).")
        return r.stdout

    def session(self):
        status = json.loads(self.run("status")).get("status")
        if status == "unlocked":
            return
        # Prompts (email, master password, 2FA) go to the terminal on stderr; only
        # the session key comes back on stdout, and it stays in this process.
        print("Log in to your personal Bitwarden vault:" if status == "unauthenticated"
              else "Unlock your personal Bitwarden vault:", file=sys.stderr)
        key = subprocess.run(["bw", "login" if status == "unauthenticated" else "unlock", "--raw"],
                             stdout=subprocess.PIPE, text=True, env=self.env).stdout.strip()
        if not key:
            sys.exit("Bitwarden login/unlock did not complete. If Bitwarden said \"Please update your app\", "
                     "the pinned bw CLI is too old for the server: run `git pull && ./bootstrap.sh` "
                     "(it installs the bw version pinned in mise.toml), then `mise run secrets:escrow`. "
                     f"Installed: bw {self.version()}.")
        self.env["BW_SESSION"] = key

    def version(self):
        r = subprocess.run(["bw", "--version"], capture_output=True, text=True)
        return r.stdout.strip() or "unknown"

    def encoded(self, item):
        return base64.b64encode(json.dumps(item).encode()).decode()


def main():
    project = os.environ.get("BWS_PROJECT_ID")
    if not os.environ.get("BWS_ACCESS_TOKEN") or not project:
        sys.exit("Set BWS_ACCESS_TOKEN and BWS_PROJECT_ID first (see README, One-time setup).")
    for tool in ("bws", "bw"):
        if not shutil.which(tool):
            sys.exit(f"{tool} not found: run `mise install`.")

    values = read_keys(project)
    bw = Bw()
    bw.session()
    bw.run("sync")
    item = find_note(json.loads(bw.run("list", "items", "--search", NOTE_NAME)))
    if item is None:
        template = json.loads(bw.run("get", "template", "item"))
        bw.run("create", "item", stdin=bw.encoded(new_item(template, values)))
        result = "created"
    elif up_to_date(item, values):
        result = "already up to date"
    else:
        bw.run("edit", "item", item["id"], stdin=bw.encoded(updated(item, values)))
        result = "updated"
    remember(values)
    print(f'Personal vault note "{NOTE_NAME}": {result} ({", ".join(KEYS)}).')


if __name__ == "__main__":
    main()
