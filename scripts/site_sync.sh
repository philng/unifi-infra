#!/usr/bin/env bash
# Back up / restore the site-specific files that are kept out of git
# (imports, generated config, discovered IDs/MACs, local overrides, and the
# already-encrypted OpenTofu state) to the encrypted rclone remote.
#   scripts/site_sync.sh backup    # site/<stamp>.tar.gz, copied to site/latest.tar.gz
#   scripts/site_sync.sh restore   # fills in missing local files only, never overwrites
# One archive per backup: Drive is slow per file, not per byte. The copy to
# latest happens on Drive's side. Run through bin/tf-env so the rclone crypt
# remote is configured.
set -euo pipefail
cd "$(dirname "$0")/.."
remote="${UNIFI_BACKUP_REMOTE:-unifibackup}:site"
files() {
  for f in existing_imports.tf existing.generated.tf ./*.auto.tfvars.json site.auto.tfvars terraform.tfstate*; do
    [ -f "$f" ] && printf '%s\n' "${f#./}"
  done
  return 0
}

case "${1:-}" in
  backup)
    stamp="$(date -u +%Y%m%dT%H%M%SZ)"
    tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
    files > "$tmp/list"
    [ -s "$tmp/list" ] || { echo "no site files to back up"; exit 0; }
    tar -czf "$tmp/site.tar.gz" -T "$tmp/list"
    rclone copyto "$tmp/site.tar.gz" "$remote/$stamp.tar.gz"
    rclone copyto "$remote/$stamp.tar.gz" "$remote/latest.tar.gz"
    echo "site files backed up to $remote/$stamp.tar.gz (encrypted)" ;;
  restore)
    tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
    if rclone copyto "$remote/latest.tar.gz" "$tmp/site.tar.gz" 2>/dev/null; then
      mkdir "$tmp/x" && tar -xzf "$tmp/site.tar.gz" -C "$tmp/x"
      cp -n "$tmp"/x/* . 2>/dev/null || true   # never overwrites local files
    else
      # Backups made before archives: a plain folder.
      rclone copy "$remote/latest" . --max-depth 1 --ignore-existing \
        --include existing_imports.tf --include existing.generated.tf \
        --include '*.auto.tfvars.json' --include site.auto.tfvars --include 'terraform.tfstate*'
    fi
    echo "restored missing site files from $remote/latest" ;;
  *) echo "usage: $0 backup|restore" >&2; exit 2 ;;
esac
