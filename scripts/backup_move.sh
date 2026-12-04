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
if [ -n "${UNIFI_BACKUP_LEGACY_TARGET:-}" ] && [ -z "${1:-}" ]; then
  id=$(bws secret list "$BWS_PROJECT_ID" --output json |
       python3 -c 'import json,sys; k=sys.argv[1]; print(next((s["id"] for s in json.load(sys.stdin) if s["key"]==k), ""))' "$legacy_key")
  if [ -n "$id" ]; then
    bws secret delete "$id" --output none && echo "Removed $legacy_key from Bitwarden (the folder is set in mise.toml now)."
  fi
fi
