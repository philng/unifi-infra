#!/usr/bin/env bash
# Back up / restore the site-specific files that are kept out of git
# (imports, generated config, discovered IDs/MACs, local overrides, and the
# already-encrypted OpenTofu state) to the encrypted rclone remote.
#   scripts/site_sync.sh backup    # timestamped copy + site/latest
#   scripts/site_sync.sh restore   # fills in missing local files only, never overwrites
# Run through bin/tf-env so the rclone crypt remote is configured.
set -euo pipefail
cd "$(dirname "$0")/.."
remote="${UNIFI_BACKUP_REMOTE:-unifibackup}:site"
filters=(--max-depth 1
  --include existing_imports.tf --include existing.generated.tf
  --include '*.auto.tfvars.json' --include site.auto.tfvars --include 'terraform.tfstate*')

case "${1:-}" in
  backup)
    stamp="$(date -u +%Y%m%dT%H%M%SZ)"
    rclone copy . "$remote/$stamp" "${filters[@]}"
    rclone sync . "$remote/latest" "${filters[@]}"
    echo "site files backed up to $remote/$stamp (encrypted)" ;;
  restore)
    rclone copy "$remote/latest" . "${filters[@]}" --ignore-existing
    echo "restored missing site files from $remote/latest" ;;
  *) echo "usage: $0 backup|restore" >&2; exit 2 ;;
esac
