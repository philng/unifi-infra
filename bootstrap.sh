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
# The lock file pins the provider's checksums for every platform, CI included.
if ! git ls-files --error-unmatch .terraform.lock.hcl >/dev/null 2>&1; then
  echo "New .terraform.lock.hcl (provider checksums): commit it (README: Provider checksums)."
elif ! git diff --quiet -- .terraform.lock.hcl; then
  echo ".terraform.lock.hcl changed: commit it if you meant to change the provider (README: Provider checksums)."
fi

step "Encrypted Drive backup remote"
# Same as `mise run backup:check`: creates the folder on first run and prints
# rclone's own error if something's wrong.
ok_file="${XDG_CACHE_HOME:-$HOME/.cache}/unifi-infra/backup-check.ok"
if [ -n "$(find "$ok_file" -mtime -7 2>/dev/null)" ] &&
   [ "$(cat "$ok_file")" = "gdrive:${UNIFI_BACKUP_DRIVE_PATH:-Backups/unifi-infra}" ]; then
  echo "worked in the last 7 days (mise run backup:check to test again)"
elif ! bin/tf-env scripts/backup_check.sh; then
  echo "WARNING: Drive backup remote not working (see above); snapshots will stay local only."
  echo "Fix it, then check again with: mise run backup:check"
fi

step "Site files"
# The rollout stages are gone: drop a leftover `stage = ...` line and the
# HomeBase port file so tofu doesn't warn about undeclared variables.
if [ -f site.auto.tfvars ] && grep -qE '^[[:space:]]*stage[[:space:]]*=' site.auto.tfvars; then
  sed -i.bak -E '/^[[:space:]]*stage[[:space:]]*=/d' site.auto.tfvars && rm -f site.auto.tfvars.bak
  echo "removed the old stage setting from site.auto.tfvars"
fi
rm -f switch_ports.auto.tfvars.json
# Another machine may already have set up: pull its site files from Drive.
[ -f existing_imports.tf ] || bin/tf-env scripts/site_sync.sh restore >/dev/null 2>&1 || true

# One time: a state from the old filipowm/unifi provider is moved to the new
# one (README: Switching provider). Like the rest, it stops at the plan.
if [ -f terraform.tfstate ]; then
  case "$(bin/tf state pull)" in
    *filipowm/unifi*)
      step "Switch provider (one time, README: Switching provider)"
      scripts/provider_switch.sh
      exit 0
      ;;
  esac
fi

step "Discover existing config (read-only)"
# Rerun every time so newer matching rules apply. It only reads the controller.
mise run discover >/dev/null && echo "discovery files up to date"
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
echo "Review the plan above. If it changes anything you want: mise run apply, then mise run verify."
