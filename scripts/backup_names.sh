#!/usr/bin/env bash
# Give backups made with encrypted file names readable names on Drive, so you
# can see each snapshot's timestamp and description there. Contents stay
# encrypted; only the names change (<name>.bin). Server-side renames, nothing
# is downloaded. Safe to rerun: does nothing once every name is readable.
#   mise run backup:names        (./bootstrap.sh runs it too)
# Run through bin/tf-env, which points the remote at the Drive folder.
set -uo pipefail
target="${UNIFI_BACKUP_TARGET:?run through bin/tf-env (mise run backup:names)}"
remote="${UNIFI_BACKUP_REMOTE:-unifibackup}"
R=$(printf '%s' "$remote" | tr '[:lower:]-' '[:upper:]_')
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT

# Read the folder the old way (encrypted names); readable-named files are skipped.
export "RCLONE_CONFIG_${R}_FILENAME_ENCRYPTION=standard"
if ! rclone lsf -R --files-only "$remote:" >"$tmp/old" 2>"$tmp/err"; then
  if grep -qi 'directory not found' "$tmp/err"; then
    echo "No backup folder on Drive yet (nothing to rename)."; exit 0
  fi
  grep -iv 'notice' "$tmp/err" | tail -5 | sed 's/^/  rclone: /'
  echo "WARNING: couldn't list $target (error above). Nothing renamed; rerun mise run backup:names."
  exit 1
fi
if [ ! -s "$tmp/old" ]; then
  echo "Backup names on Drive are readable (nothing to rename)."
  exit 0
fi
n=$(wc -l <"$tmp/old" | tr -d ' ')
echo "Renaming $n backup file(s) on Drive to readable names (contents stay encrypted)..."
# Each line: <plain name> \t <encrypted name>.
tr '\n' '\0' <"$tmp/old" | xargs -0 rclone cryptdecode --reverse "$remote:" >"$tmp/map" 2>/dev/null ||
  { echo "WARNING: couldn't work out the old names. Nothing renamed; rerun mise run backup:names."; exit 1; }
fail=0
while IFS= read -r line; do
  plain="${line%% 	 *}"; enc="${line##* 	 }"
  [ -n "$plain" ] && [ -n "$enc" ] && [ "$plain" != "$line" ] || continue
  if rclone moveto "$target/$enc" "$target/$plain.bin" 2>"$tmp/err"; then
    echo "  $plain"
  else
    tail -3 "$tmp/err" | sed 's/^/  rclone: /'; fail=1
  fi
done <"$tmp/map"
rclone rmdirs "$target" --leave-root 2>/dev/null || true   # empty folders with old names
[ "$fail" = 0 ] || { echo "Some renames failed (above); rerun mise run backup:names to finish."; exit 1; }
echo "  done"
