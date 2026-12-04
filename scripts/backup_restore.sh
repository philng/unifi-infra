#!/usr/bin/env bash
# Download and decrypt one snapshot from Drive into snapshots/<stamp>/.
#   mise run backup:restore -- <stamp>      (stamps: mise run backup:list)
# Handles <stamp>.tar.gz archives and the older one-folder-per-snapshot layout.
set -euo pipefail
cd "$(dirname "$0")/.."
stamp="${1:?usage: mise run backup:restore -- <timestamp> (see mise run backup:list)}"
stamp="${stamp%.tar.gz}"; stamp="${stamp%/}"
remote="${UNIFI_BACKUP_REMOTE:-unifibackup}"
mkdir -p snapshots
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
if rclone copyto "$remote:$stamp.tar.gz" "$tmp/s.tar.gz" 2>/dev/null; then
  tar -xzf "$tmp/s.tar.gz" -C snapshots
else
  rclone copy "$remote:$stamp" "snapshots/$stamp"
fi
echo "restored to snapshots/$stamp"
