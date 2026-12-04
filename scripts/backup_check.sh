#!/usr/bin/env bash
# Diagnose the encrypted Drive backup remote: mise run backup:check
# Prints which rclone settings are present (names only, never values), then
# tests the Drive sign-in while creating the backup folder if it's missing, and
# does an encrypted write and read back. Shows rclone's own error on failure.
# Run through bin/tf-env (the mise task does), so the RCLONE_CONFIG_* secrets
# from Bitwarden are in the environment.
set -uo pipefail
remote="${UNIFI_BACKUP_REMOTE:-unifibackup}"
R=$(printf '%s' "$remote" | tr '[:lower:]-' '[:upper:]_')
fail() { printf 'FAIL: %s\n' "$*"; exit 1; }
run() { # run rclone, show its error output only if it fails
  local out; out=$(rclone "$@" 2>&1) && return 0
  printf '%s\n' "$out" | grep -v '^\s*$' | tail -15 | sed 's/^/  rclone: /'
  return 1
}

command -v rclone >/dev/null || fail "rclone not found: run mise install"
echo "Remote: $remote: (encrypted) -> ${UNIFI_BACKUP_TARGET:-?} on Drive"
missing=0
for k in RCLONE_CONFIG_GDRIVE_TYPE RCLONE_CONFIG_GDRIVE_SCOPE RCLONE_CONFIG_GDRIVE_TOKEN \
         "RCLONE_CONFIG_${R}_TYPE" \
         "RCLONE_CONFIG_${R}_PASSWORD" "RCLONE_CONFIG_${R}_PASSWORD2"; do
  if [ -n "${!k:-}" ]; then echo "  ok      $k"; else echo "  MISSING $k"; missing=1; fi
done
[ "$missing" = 0 ] || fail "settings missing from Bitwarden: rerun ./bootstrap.sh (secrets:setup creates them)"

# Three rclone calls in all: Drive is slow per call (each one also refreshes
# the sign-in token), so each step proves as much as it can.
echo "Drive sign-in and backup folder..."
run mkdir "$remote:" || fail "Google Drive rejected the sign-in or the folder. If it's the sign-in: delete RCLONE_CONFIG_GDRIVE_TOKEN in Bitwarden, then rerun ./bootstrap.sh to sign in again"
echo "  ok"
echo "Encrypted write and read back..."
# A fixed name, overwritten each time, so there's nothing to delete.
probe=".backup-check"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
printf '%s\n' "$stamp" | run rcat "$remote:$probe" || fail "encrypted write failed"
[ "$(rclone cat "$remote:$probe" 2>/dev/null)" = "$stamp" ] || fail "read back failed (wrong crypt password/salt?)"
echo "  ok"
# Lets bootstrap skip this check for a week (mise run backup:check always runs it).
cache="${XDG_CACHE_HOME:-$HOME/.cache}/unifi-infra"
mkdir -p "$cache" && printf '%s\n' "${UNIFI_BACKUP_TARGET:-$remote}" > "$cache/backup-check.ok"
echo "Drive backup remote works."
