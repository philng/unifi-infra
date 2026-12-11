#!/usr/bin/env bash
# Set up the encrypted Drive backup for this repo (README: Off-site backups).
# Safe to rerun: it only adds what's missing.
#   scripts/drive_setup.sh            # bootstrap: setup, then check (skipped for 7 days after a pass)
#   scripts/drive_setup.sh --check    # always check (mise run backup:check)
# The keys and the Drive sign-in live in drive-backup's own Bitwarden project
# ($DRIVE_BACKUP_PROJECT). The first time, an existing sign-in and keys are
# copied there from this repo's project (UNIFI_BACKUP_PASSWORD/SALT), so the
# backups already on Drive stay readable.
set -euo pipefail
cd "$(dirname "$0")/.."
for t in bws-kit drive-backup; do
  command -v "$t" >/dev/null || { echo "FAIL: $t not installed: run ./bootstrap.sh" >&2; exit 1; }
done
project="${DRIVE_BACKUP_PROJECT:-drive-backup}"

if [ "${1:-}" != --check ]; then
  have=$(bws-kit keys -p "$project" 2>/dev/null || true)
  if ! grep -qx DRIVE_BACKUP_PASSWORD <<<"$have" && bws-kit keys | grep -qx UNIFI_BACKUP_PASSWORD; then
    echo "Moving the Drive sign-in and keys to the $project project (one time; nothing is overwritten)"
    drive-backup adopt --from "$(bws-kit creds get BWS_PROJECT_ID)" \
      --password-key UNIFI_BACKUP_PASSWORD --salt-key UNIFI_BACKUP_SALT
  fi
  # Creates whatever is still missing (keys, sign-in) and offers to copy the
  # keys to your personal vault. Its check runs below instead.
  drive-backup setup --no-check
fi

if [ "${1:-}" = --check ]; then
  drive-backup check
else
  drive-backup check --max-age 7
fi
