#!/usr/bin/env bash
# Move existing Drive backups to the current folder (UNIFI_BACKUP_DRIVE_PATH in
# mise.toml), server-side, without decrypting anything.
#   mise run backup:move                   # from the folder an older setup kept in Bitwarden
#   mise run backup:move -- <old/folder>   # from any old folder, e.g. after changing the path
# Idempotent: does nothing when there's nothing to move. Run via bin/tf-env.
set -uo pipefail
new="${UNIFI_BACKUP_TARGET:?run through bin/tf-env (mise run backup:move)}"
old="${1:+gdrive:$1}"
old="${old:-${UNIFI_BACKUP_LEGACY_TARGET:-}}"
r=$(printf '%s' "${UNIFI_BACKUP_REMOTE:-unifibackup}" | tr '[:lower:]-' '[:upper:]_')
legacy_key="RCLONE_CONFIG_${r}_REMOTE"

if [ -z "$old" ] || [ "$old" = "$new" ]; then
  echo "Backups are in $new (nothing to move)."
else
  if rclone lsf --max-depth 1 "$old" >/dev/null 2>&1; then
    echo "Moving backups: $old -> $new"
    rclone move "$old" "$new" --delete-empty-src-dirs || { echo "FAIL: move stopped. Each file is in the old or the new folder; rerun to finish."; exit 1; }
    rclone rmdir "$old" 2>/dev/null || true
    echo "  moved"
  else
    echo "No backups at $old (nothing to move)."
  fi
fi

# The folder used to be stored in Bitwarden; it now comes from mise.toml.
# `bws run` doesn't pass the access token on to the command it runs, so
# bin/bws-creds loads it again (keychain or env) for these two calls.
if [ -n "${UNIFI_BACKUP_LEGACY_TARGET:-}" ] && [ -z "${1:-}" ]; then
  creds="$(cd "$(dirname "$0")/.." && pwd)/bin/bws-creds"
  if ! list=$("$creds" sh -c 'bws secret list "$BWS_PROJECT_ID" --output json'); then
    echo "WARNING: couldn't list Bitwarden secrets (error above), so $legacy_key is still there."
    echo "It's harmless (the folder now comes from mise.toml); rerun mise run backup:move to remove it."
    exit 0
  fi
  id=$(printf '%s' "$list" | python3 -c '
import json, sys
try:
    secrets = json.load(sys.stdin)
except ValueError:
    sys.exit("unexpected output from bws secret list")
print(next((s["id"] for s in secrets if s.get("key") == sys.argv[1]), ""))' "$legacy_key") || exit 0
  if [ -z "$id" ]; then
    :  # already removed
  elif "$creds" bws secret delete "$id" --output none; then
    echo "Removed $legacy_key from Bitwarden (the folder is set in mise.toml now)."
  else
    echo "WARNING: couldn't remove $legacy_key from Bitwarden (error above); rerun mise run backup:move."
  fi
fi
