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
if bin/tf-env sh -c 'rclone lsd "$UNIFI_BACKUP_REMOTE:" >/dev/null 2>&1'; then
  echo "reachable"
else
  echo "WARNING: Drive backup remote not reachable; snapshots will stay local only."
fi

step "Stage 0: import existing config (read-only)"
# Another machine may already have done this: pull its site files from Drive.
[ -f existing_imports.tf ] || bin/tf-env scripts/site_sync.sh restore >/dev/null 2>&1 || true
if [ ! -f existing_imports.tf ]; then
  read -rp "MAC of the switch the HomeBase plugs into (Enter to skip): " mac
  mise run discover -- ${mac:+--homebase-switch-mac "$mac"}
fi
if [ ! -f existing.generated.tf ]; then
  bin/tf plan -input=false -generate-config-out=existing.generated.tf >/dev/null 2>&1 || true
fi
# Always (idempotent): also repairs a file hardened by an older version.
[ -f existing.generated.tf ] && python3 scripts/protect_generated.py existing.generated.tf
mise run plan

step "Done"
echo "Review the plan above (at stage 0 it must only import: 0 to add/change/destroy)."
echo "Then: mise run apply, then mise run verify. Next stages: README, Rollout."
