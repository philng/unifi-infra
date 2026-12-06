#!/usr/bin/env bash
# mise run provider:switch: one-time move of the state from the filipowm/unifi
# provider to ubiquiti-community/unifi (README: Switching provider).
#
# Run it once, after the `git pull` that brings the new provider. The two
# providers can't read each other's state, so this forgets every
# object (OpenTofu only; nothing on the controller changes) and lets the
# import blocks adopt them again under the new provider:
#   1. snapshot the controller (skipped with --no-snapshot),
#   2. keep a copy of the state and of existing.generated.tf (*.pre-provider-switch),
#   3. forget everything in the state,
#   4. rerun discovery (read-only) and regenerate the
#      read-only config for objects this repo doesn't manage,
#   5. show the plan. It should only import; read it before `mise run apply`.
# Rerunning is safe: once the state holds no filipowm objects, it only shows the plan.
set -euo pipefail
cd "$(dirname "$0")/.."

snapshot=1
[ "${1:-}" = "--no-snapshot" ] && snapshot=0

# Installs the new provider, and the old one while the state still uses it.
bin/tf init -input=false -upgrade >/dev/null && echo "providers installed"

if [ -f terraform.tfstate ]; then
  state="$(bin/tf state pull)"
  case "$state" in
    *filipowm/unifi*) ;;
    *)
      echo "The state no longer uses filipowm/unifi: nothing to switch."
      mise run plan
      exit 0
      ;;
  esac
fi

if [ "$snapshot" = 1 ]; then
  ./bin/tf-env python3 scripts/snapshot.py --note "before provider switch"
fi

stamp="pre-provider-switch"
if [ -f terraform.tfstate ]; then
  cp -p terraform.tfstate "terraform.tfstate.$stamp" # still encrypted
  echo "state copied to terraform.tfstate.$stamp"
fi
if [ -f existing.generated.tf ]; then
  mv existing.generated.tf "existing.generated.tf.$stamp"
  echo "existing.generated.tf moved to existing.generated.tf.$stamp"
fi

if [ -f terraform.tfstate ]; then
  addresses=()
  while IFS= read -r a; do
    [ -n "$a" ] && addresses+=("$a")
  done < <(bin/tf state list)
  if [ "${#addresses[@]}" -gt 0 ]; then
    bin/tf state rm "${addresses[@]}" >/dev/null
    echo "forgot ${#addresses[@]} objects (nothing on the controller changed)"
  fi
fi

mise run discover >/dev/null && echo "discovery files up to date"

rm -f existing.generated.new.tf
bin/tf plan -input=false -generate-config-out=existing.generated.new.tf >/dev/null 2>&1 || true
if [ -s existing.generated.new.tf ]; then
  python3 scripts/protect_generated.py existing.generated.new.tf
  mv existing.generated.new.tf existing.generated.tf
fi
rm -f existing.generated.new.tf

mise run plan
echo
echo "Expected: about 63 to import, 0 to add, 6 to change, 0 to destroy. The changes:"
echo "  unifi_wlan.this (2 SSIDs): passphrase, re-sent once because an import can't read it"
echo "  unifi_client.reservation (each fixed client): skip_forget_on_destroy false -> true"
echo "If that's what it shows: mise run apply -- \"provider switch\", then mise run verify."
