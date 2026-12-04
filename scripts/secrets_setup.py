#!/usr/bin/env python3
"""Create every secret this repo needs in Bitwarden Secrets Manager.

    mise run secrets:setup            # interactive
    mise run secrets:setup -- --dry-run

Idempotent: secrets that already exist are never overwritten or read back
except where a derived value needs them (the rclone obscured keys). Values
that can be generated are generated (state passphrase, new Wi-Fi passwords,
Cameras PPSK, Drive backup password and salt). You're only asked for what
only you know: controller URL, API key (or local admin login), SSID name and
the current Wi-Fi password. The
Google Drive sign-in runs `rclone authorize` (opens a browser) and stores the
resulting token in Bitwarden, so no rclone.conf is needed on any machine.

Needs BWS_ACCESS_TOKEN (machine account with *write* access to the project)
and BWS_PROJECT_ID. Values are passed to `bws` as arguments, so they are
briefly visible to other processes of the same user on this machine.
"""
import argparse
import base64
import getpass
import json
import os
import re
import secrets
import shutil
import subprocess
import sys

BACKUP_REMOTE = os.environ.get("UNIFI_BACKUP_REMOTE", "unifibackup").upper()
DRIVE_REMOTE = "GDRIVE"
WORDLIST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wordlists", "eff_large.txt")
WIFI_WORDS = 4  # 4 words from 7,772: about 52 bits, plenty for WPA2 at home
GENERATED_WIFI = ("TF_VAR_wifi_passphrase_iot", "TF_VAR_wifi_passphrase_guest", "WIFI_PPSK_CAMERAS")


def words():
    with open(WORDLIST) as f:
        w = [line.strip() for line in f if re.fullmatch(r"[a-z]+", line.strip())]
    if len(w) < 7000:
        sys.exit(f"{WORDLIST} looks truncated ({len(w)} words).")
    return w


def wifi_pass(n=WIFI_WORDS):
    """Random words, lowercase, hyphen-separated: easy to type on a phone or TV."""
    w = words()
    return "-".join(secrets.choice(w) for _ in range(n))


def strong():
    return secrets.token_urlsafe(32)


def bws(*args):
    r = subprocess.run(["bws", *args], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"bws {args[0]} {args[1]} failed: {r.stderr.strip()}")
    return r.stdout


def obscure(value):
    r = subprocess.run(["rclone", "obscure", "-"], input=value, capture_output=True, text=True, check=True)
    return r.stdout.strip()


def ask(prompt, default=None, secret=False):
    hint = ("Enter = generate" if secret else f"Enter = {default}") if default else "required"
    label = f"{prompt} [{hint}]: "
    while True:
        v = getpass.getpass(label) if secret else input(label)
        v = v.strip() or (default or "")
        if v:
            return v


def parse_authorize(out):
    """Return the token JSON from `rclone authorize` stdout.

    Older rclone prints the token JSON between `--->` and `<---End paste`.
    Newer rclone (1.6x+, incl. the pinned 1.71) prints a base64 blob there
    that decodes to {"token": "<token JSON>"}. Accept both.
    """
    m = re.search(r"--->\s*(.*?)\s*<---", out, re.S)
    if not m:
        return None
    blob = m.group(1).strip()
    if not blob.startswith("{"):
        try:
            blob = base64.urlsafe_b64decode(blob + "=" * (-len(blob) % 4)).decode()
        except ValueError:
            return None
    try:
        data = json.loads(blob)
    except ValueError:
        return None
    if isinstance(data, dict) and isinstance(data.get("token"), str):
        try:
            data = json.loads(data["token"])
        except ValueError:
            return None
    if not isinstance(data, dict) or "access_token" not in data:
        return None
    return json.dumps(data, separators=(",", ":"))


def drive_token(client_id=None, client_secret=None, rerun="mise run secrets:setup"):
    opts = {"scope": "drive.file"}
    if client_id and client_secret:  # your own Google OAuth client (README: Off-site backups)
        opts.update(client_id=client_id, client_secret=client_secret)
    blob = base64.urlsafe_b64encode(json.dumps(opts).encode()).decode().rstrip("=")
    print("\nOpening a browser to sign rclone in to Google Drive (scope: files rclone creates only)...")
    # stderr (the sign-in link) goes to the terminal; the token comes on stdout.
    r = subprocess.run(["rclone", "authorize", "drive", blob], stdout=subprocess.PIPE, text=True)
    token = None if r.returncode else parse_authorize(r.stdout)
    if not token:
        sys.exit("rclone authorize did not return a token. Secrets saved so far are kept; "
                 f"rerun `{rerun}` to continue.")
    return token


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="show what would be created")
    ap.add_argument("--rotate-wifi", action="store_true",
                    help="replace the generated Wi-Fi passwords (IoT, Guest, Cameras key) with new ones")
    a = ap.parse_args()

    project = os.environ.get("BWS_PROJECT_ID")
    if not os.environ.get("BWS_ACCESS_TOKEN") or not project:
        sys.exit("Set BWS_ACCESS_TOKEN and BWS_PROJECT_ID first (see README, One-time setup).")
    for tool in ("bws", "rclone"):
        if not shutil.which(tool):
            sys.exit(f"{tool} not found: run `mise install`.")

    existing = {s["key"]: s for s in json.loads(bws("secret", "list", project, "--output", "json"))}
    values = {k: s.get("value") for k, s in existing.items()}
    if a.rotate_wifi:
        return rotate_wifi(existing, project, a.dry_run)
    created, kept = [], []

    def ensure(key, make, note):
        if key in existing:
            kept.append(key)
            return values[key]
        value = None if a.dry_run else make()
        if not a.dry_run:
            bws("secret", "create", key, value, project, "--note", note, "--output", "none")
            values[key] = value
        created.append(key)
        return value

    # --- only you know these ---
    ensure("UNIFI_API", lambda: ask("UniFi console URL", "https://192.168.1.1"), "Console URL, no /api")
    # Auth: an API key, or a local-only admin (no 2FA) when the console offers no API keys.
    if not any(k in existing for k in ("UNIFI_API_KEY", "UNIFI_USERNAME")):
        method = "dry-run" if a.dry_run else ask("Authenticate with an API key or a local admin? (key/local)", "key").lower()
        if method.startswith("l"):
            ensure("UNIFI_USERNAME", lambda: ask("Local admin username (local-only account, no 2FA)"), "UniFi local admin user")
            ensure("UNIFI_PASSWORD", lambda: ask("Local admin password", secret=True), "UniFi local admin password")
        elif not a.dry_run:
            ensure("UNIFI_API_KEY", lambda: ask("UniFi API key", secret=True), "UniFi Network API key")
        else:
            created.append("UNIFI_API_KEY or UNIFI_USERNAME+UNIFI_PASSWORD")
    elif "UNIFI_USERNAME" in existing:
        ensure("UNIFI_PASSWORD", lambda: ask("Local admin password", secret=True), "UniFi local admin password")
    else:
        kept.append("UNIFI_API_KEY")
    ensure("UNIFI_INSECURE", lambda: ask("Console uses its self-signed certificate? (true/false)", "true"), "Skip TLS verification")
    ensure("TF_VAR_ssid_base", lambda: ask("Main Wi-Fi name (SSID); IoT/Guest become <name>-IoT/-Guest"),
           "Main SSID name (kept out of git)")
    ensure("TF_VAR_wifi_passphrase_trusted",
           lambda: ask("CURRENT main Wi-Fi password (keeps devices connected)", wifi_pass(), secret=True),
           "Trusted SSID password")

    # --- generated ---
    ensure("TF_VAR_state_passphrase", strong, "Encrypts OpenTofu state. Losing it = losing state.")
    ensure("TF_VAR_wifi_passphrase_iot", wifi_pass, "IoT SSID password (set at creation)")
    ensure("TF_VAR_wifi_passphrase_guest", wifi_pass, "Guest SSID password")
    ensure("WIFI_PPSK_CAMERAS", wifi_pass, "Cameras PPSK on the IoT SSID (mise run wifi:ppsk)")

    # --- encrypted Drive backups ---
    pw = ensure("UNIFI_BACKUP_PASSWORD", strong, "rclone crypt password. Losing it = Drive backups unreadable.")
    salt = ensure("UNIFI_BACKUP_SALT", strong, "rclone crypt salt. Losing it = Drive backups unreadable.")
    ensure(f"RCLONE_CONFIG_{DRIVE_REMOTE}_TYPE", lambda: "drive", "rclone Drive remote")
    ensure(f"RCLONE_CONFIG_{DRIVE_REMOTE}_SCOPE", lambda: "drive.file", "rclone Drive remote")
    ensure(f"RCLONE_CONFIG_{DRIVE_REMOTE}_TOKEN",
           lambda: drive_token(values.get(f"RCLONE_CONFIG_{DRIVE_REMOTE}_CLIENT_ID"),
                               values.get(f"RCLONE_CONFIG_{DRIVE_REMOTE}_CLIENT_SECRET")),
           "rclone Drive OAuth token")
    ensure(f"RCLONE_CONFIG_{BACKUP_REMOTE}_TYPE", lambda: "crypt", "rclone crypt remote")
    # The Drive folder is plain config (UNIFI_BACKUP_DRIVE_PATH in mise.toml), set by bin/backup-path-env.
    ensure(f"RCLONE_CONFIG_{BACKUP_REMOTE}_PASSWORD", lambda: obscure(pw), "rclone-obscured UNIFI_BACKUP_PASSWORD")
    ensure(f"RCLONE_CONFIG_{BACKUP_REMOTE}_PASSWORD2", lambda: obscure(salt), "rclone-obscured UNIFI_BACKUP_SALT")

    verb = "Would create" if a.dry_run else "Created"
    print(f"\n{verb} {len(created)}: {', '.join(created) or 'nothing'}")
    print(f"Already present, left untouched: {len(kept)}")
    if not a.dry_run:
        offer_escrow(values)


def rotate_wifi(existing, project, dry_run):
    """New random-word passwords for the generated Wi-Fi secrets. Values are never printed."""
    for key in GENERATED_WIFI:
        if dry_run:
            print(f"Would replace {key}")
        elif key in existing:
            bws("secret", "edit", existing[key]["id"], "--value", wifi_pass(), "--output", "none")
            print(f"Replaced {key}")
        else:
            bws("secret", "create", key, wifi_pass(), project, "--note", "Generated Wi-Fi password", "--output", "none")
            print(f"Created {key}")
    if not dry_run:
        print("\nNew passwords are in Bitwarden. Next (README, Changing a Wi-Fi password):\n"
              "  mise run plan && mise run apply   # Guest SSID\n"
              "  mise run wifi:ppsk                # IoT password and Cameras key")


def offer_escrow(values):
    """Offer to copy the recovery keys into the personal vault (secrets:escrow)."""
    import secrets_escrow
    keys = {k: values.get(k) for k in secrets_escrow.KEYS}
    if all(keys.values()) and secrets_escrow.escrow_current(keys):
        return
    print("\nRecovery keys (TF_VAR_state_passphrase, UNIFI_BACKUP_PASSWORD, UNIFI_BACKUP_SALT) are not yet "
          "copied to your personal Bitwarden vault. Without them you can't read state or Drive backups "
          "if the Secrets Manager project is ever lost.")
    if not sys.stdin.isatty():
        print("Run `mise run secrets:escrow` to copy them.")
        return
    if ask("Copy them now with the Bitwarden CLI? (y/n)", "y").lower().startswith("y"):
        if subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "secrets_escrow.py")]).returncode:
            print("Escrow didn't finish. Secrets Manager is unaffected; rerun `mise run secrets:escrow` later.")
    else:
        print("Skipped. Run `mise run secrets:escrow` whenever you're ready.")


if __name__ == "__main__":
    main()
