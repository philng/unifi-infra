#!/usr/bin/env python3
"""Create every secret this repo needs in Bitwarden Secrets Manager.

    mise run secrets:setup            # interactive
    mise run secrets:setup -- --dry-run

Idempotent: secrets that already exist are never overwritten. Values that
can be generated are generated (state passphrase, new Wi-Fi passwords,
Cameras PPSK). You're only asked for what only you know: controller URL, API
key (or local admin login), SSID name and the current Wi-Fi password. The
Drive backup's keys and sign-in are drive-backup's, in its own Bitwarden
project (scripts/drive_setup.sh, README: Off-site backups).

Needs BWS_ACCESS_TOKEN (machine account with *write* access to the project)
and BWS_PROJECT_ID. Values are passed to `bws` as arguments, so they are
briefly visible to other processes of the same user on this machine.
"""
import argparse
import getpass
import json
import os
import re
import secrets
import shutil
import subprocess
import sys

WORDLIST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wordlists", "eff_large.txt")
WIFI_WORDS = 4  # 4 words from 7,772: about 52 bits, plenty for WPA2 at home
GENERATED_WIFI = ("TF_VAR_wifi_passphrase_iot", "TF_VAR_wifi_passphrase_guest", "WIFI_PPSK_CAMERAS")
TRUSTED_WIFI = "TF_VAR_wifi_passphrase_trusted"
TRUSTED_WORDS = 5  # the main Wi-Fi gets one more word: about 65 bits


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


def ask(prompt, default=None, secret=False):
    hint = ("Enter = generate" if secret else f"Enter = {default}") if default else "required"
    label = f"{prompt} [{hint}]: "
    while True:
        v = getpass.getpass(label) if secret else input(label)
        v = v.strip() or (default or "")
        if v:
            return v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="show what would be created")
    ap.add_argument("--rotate-wifi", action="store_true",
                    help="replace the generated Wi-Fi passwords (IoT, Guest, Cameras key) with new ones")
    ap.add_argument("--trusted", action="store_true",
                    help="with --rotate-wifi: replace only the main (Trusted) Wi-Fi password instead")
    a = ap.parse_args()
    if a.trusted and not a.rotate_wifi:
        ap.error("--trusted only works with --rotate-wifi (mise run secrets:rotate-wifi -- --trusted)")

    project = os.environ.get("BWS_PROJECT_ID")
    if not os.environ.get("BWS_ACCESS_TOKEN") or not project:
        sys.exit("Set BWS_ACCESS_TOKEN and BWS_PROJECT_ID first (see README, One-time setup).")
    if not shutil.which("bws"):
        sys.exit("bws not found: run `mise install`.")

    existing = {s["key"]: s for s in json.loads(bws("secret", "list", project, "--output", "json"))}
    values = {k: s.get("value") for k, s in existing.items()}
    if a.rotate_wifi and a.trusted:
        return rotate_trusted(existing, a.dry_run)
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
        print("\nNew passwords are in Bitwarden. Next (README, Changing a Wi-Fi password), one at a time:\n"
              "  mise run plan\n"
              "  mise run apply\n"
              "  mise run wifi:ppsk")


def rotate_trusted(existing, dry_run):
    """A new random-word password for the main Wi-Fi. Never printed: read it in the Bitwarden web app."""
    if TRUSTED_WIFI not in existing:
        sys.exit(f"{TRUSTED_WIFI} isn't in Bitwarden yet: run `mise run secrets:setup` first.")
    if dry_run:
        print(f"Would replace {TRUSTED_WIFI}")
        return
    bws("secret", "edit", existing[TRUSTED_WIFI]["id"], "--value", wifi_pass(TRUSTED_WORDS), "--output", "none")
    print(f"Replaced {TRUSTED_WIFI}. Every device on the main Wi-Fi loses its connection at the apply.\n"
          "Read the new password in the Bitwarden web app. Next (README, Changing a Wi-Fi password), "
          "from a wired machine, one at a time:\n"
          "  mise run plan\n"
          "  mise run apply\n"
          "  mise run verify")


def offer_escrow(values):
    """Offer to copy the recovery keys into the personal vault (secrets:escrow)."""
    import secrets_escrow
    keys = {k: values.get(k) for k in secrets_escrow.KEYS}
    if all(keys.values()) and secrets_escrow.escrow_current(keys):
        return
    print("\nThe recovery key (TF_VAR_state_passphrase) is not yet copied to your personal Bitwarden "
          "vault. Without it you can't read the state if the Secrets Manager project is ever lost.")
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
