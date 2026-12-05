#!/usr/bin/env bash
# Move existing Drive backups to the current folder (UNIFI_BACKUP_DRIVE_PATH in
# mise.toml), server-side, without decrypting anything. Use it after changing
# that path:
#   mise run backup:move -- <old/folder>
# Idempotent: does nothing when there's nothing to move. Run via bin/tf-env.
set -uo pipefail
new="${UNIFI_BACKUP_TARGET:?run through bin/tf-env (mise run backup:move)}"
[ -n "${1:-}" ] || { echo "usage: mise run backup:move -- <old/folder>"; exit 2; }
old="gdrive:$1"

if [ "$old" = "$new" ]; then
  echo "Backups are in $new (nothing to move)."
elif rclone lsf --max-depth 1 "$old" >/dev/null 2>&1; then
  echo "Moving backups: $old -> $new"
  rclone move "$old" "$new" --delete-empty-src-dirs || { echo "FAIL: move stopped. Each file is in the old or the new folder; rerun to finish."; exit 1; }
  rclone rmdir "$old" 2>/dev/null || true
  echo "  moved"
else
  echo "No backups at $old (nothing to move)."
fi
