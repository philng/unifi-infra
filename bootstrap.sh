#!/usr/bin/env bash
# One-command setup, and the single entry point (README: Quick start).
# Safe to rerun: every step skips itself when already done.
#   git pull && ./bootstrap.sh
# Prereqs (manual, once): a Bitwarden Secrets Manager project + machine account
# token (read & write), and a UniFi API key or local admin login. Nothing here
# changes the network: it stops after showing the plan for you to review.
set -euo pipefail
cd "$(dirname "$0")"
step() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }

step "mise"
if ! command -v mise >/dev/null 2>&1; then
  curl -fsSL https://mise.run | sh
  export PATH="$HOME/.local/bin:$PATH"
fi
mise trust -q . && mise install
# Use the pinned tools and mise.toml's [env] (e.g. UNIFI_BACKUP_REMOTE) for the
# rest of this script, even if mise isn't activated in your shell.
eval "$(mise env -s bash)"

step "Bitwarden credentials"
for name in BWS_ACCESS_TOKEN BWS_PROJECT_ID; do
  if [ -n "${!name:-}" ] || [ -n "$(bin/bws-creds get "$name")" ]; then
    echo "$name: saved"
  else
    read -rsp "$name: " value; echo
    bin/bws-creds set "$name" "$value"
  fi
done

step "Secrets (creates only missing ones; offers to copy recovery keys to your vault)"
mise run secrets:setup

step "OpenTofu init"
bin/tf init -input=false >/dev/null && echo "initialised"

step "Encrypted Drive backup remote"
# Same as `mise run backup:check`: creates the folder on first run and prints
# rclone's own error if something's wrong.
bin/tf-env scripts/backup_move.sh || true   # older setups: move backups to the current folder
bin/tf-env scripts/backup_names.sh || true  # older backups: readable names on Drive
ok_file="${XDG_CACHE_HOME:-$HOME/.cache}/unifi-infra/backup-check.ok"
if [ -n "$(find "$ok_file" -mtime -7 2>/dev/null)" ] &&
   [ "$(cat "$ok_file")" = "gdrive:${UNIFI_BACKUP_DRIVE_PATH:-Backups/unifi-infra}" ]; then
  echo "worked in the last 7 days (mise run backup:check to test again)"
elif ! bin/tf-env scripts/backup_check.sh; then
  echo "WARNING: Drive backup remote not working (see above); snapshots will stay local only."
  echo "Fix it, then check again with: mise run backup:check"
fi

step "Stage 0: import existing config (read-only)"
# Another machine may already have done this: pull its site files from Drive.
[ -f existing_imports.tf ] || bin/tf-env scripts/site_sync.sh restore >/dev/null 2>&1 || true
if [ ! -f existing_imports.tf ]; then
  read -rp "MAC of the switch the HomeBase plugs into (Enter to skip): " mac
  mise run discover -- ${mac:+--homebase-switch-mac "$mac"}
else
  # Rerun (read-only) so newer matching rules apply; keeps the HomeBase switch.
  mise run discover >/dev/null
fi
# Generate read-only config for any imported object that has none yet (all of
# them on the first run), harden it, and add it to existing.generated.tf.
rm -f existing.generated.new.tf
bin/tf plan -input=false -generate-config-out=existing.generated.new.tf >/dev/null 2>&1 || true
if [ -s existing.generated.new.tf ]; then
  python3 scripts/protect_generated.py existing.generated.new.tf
  cat existing.generated.new.tf >> existing.generated.tf
fi
rm -f existing.generated.new.tf
# Always (idempotent): also repairs a file hardened by an older version.
[ -f existing.generated.tf ] && python3 scripts/protect_generated.py existing.generated.tf
mise run plan

step "Done"
echo "Review the plan above (at stage 0 it must only import: 0 to add/change/destroy)."
echo "Then: mise run apply, then mise run verify. Next stages: README, Rollout."
