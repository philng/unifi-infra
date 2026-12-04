#!/usr/bin/env bash
# Download and decrypt one snapshot from Drive into snapshots/<name>/.
#   mise run backup:restore -- <timestamp>   (names: mise run backup:list)
# The timestamp alone is enough; the full name (with its description) works too.
# Handles <name>.tar.gz archives and the older one-folder-per-snapshot layout.
set -euo pipefail
cd "$(dirname "$0")/.."
want="${1:?usage: mise run backup:restore -- <timestamp> (see mise run backup:list)}"
want="${want%.tar.gz}"; want="${want%/}"
remote="${UNIFI_BACKUP_REMOTE:-unifibackup}"
all=$(rclone lsf --max-depth 1 "$remote:" --exclude site/ --exclude .backup-check) ||
  { echo "FAIL: couldn't list the snapshots on Drive (error above; diagnose: mise run backup:check)" >&2; exit 1; }
matches=$(printf '%s\n' "$all" | awk -v w="$want" 'index($0, w) == 1')
count=$(printf '%s' "$matches" | grep -c . || true)
if [ "$count" = 0 ]; then
  echo "No snapshot on Drive starts with $want (see mise run backup:list)." >&2; exit 1
elif [ "$count" != 1 ]; then
  echo "More than one snapshot starts with $want; give more of the name:" >&2
  printf '%s\n' "$matches" | sed 's/^/  /' >&2; exit 1
fi
name="${matches%.tar.gz}"; name="${name%/}"
mkdir -p snapshots
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
if [ "$matches" != "${matches%.tar.gz}" ]; then
  rclone copyto "$remote:$matches" "$tmp/s.tar.gz"
  tar -xzf "$tmp/s.tar.gz" -C snapshots
else
  rclone copy "$remote:$name" "snapshots/$name"
fi
echo "restored to snapshots/$name"
[ -f "snapshots/$name/note.txt" ] && cat "snapshots/$name/note.txt"
exit 0
