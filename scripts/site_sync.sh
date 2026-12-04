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
limit="${UNIFI_BACKUP_TIMEOUT:-300}"
# Run rclone, but stop it after $limit seconds (portable: no GNU timeout on macOS).
rc() {
  rclone "$@" </dev/null & local pid=$!
  # The watchdog's output goes nowhere, so it can't hold a pipe open.
  ( sleep "$limit"; kill -TERM "$pid" ) >/dev/null 2>&1 &
  local dog=$! status=0
  wait "$pid" || status=$?
  pkill -P "$dog" 2>/dev/null || true; kill "$dog" 2>/dev/null || true
  [ "$status" != 143 ] || echo "TIMEOUT: rclone took over ${limit}s and was stopped." >&2
  return "$status"
}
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
    echo "uploading site files ($(du -h "$tmp/site.tar.gz" | cut -f1)) to $remote/ ..."
    rc copyto "$tmp/site.tar.gz" "$remote/$stamp.tar.gz" ||
      { echo "FAIL: upload didn't finish; local files are unchanged. Retry: mise run site:backup (diagnose: mise run backup:check)" >&2; exit 1; }
    rc copyto "$remote/$stamp.tar.gz" "$remote/latest.tar.gz" ||
      { echo "FAIL: updating latest.tar.gz didn't finish ($stamp.tar.gz is uploaded). Retry: mise run site:backup" >&2; exit 1; }
    echo "site files backed up to $remote/$stamp.tar.gz (encrypted)" ;;
  restore)
    tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
    if rc copyto "$remote/latest.tar.gz" "$tmp/site.tar.gz" 2>/dev/null; then
      mkdir "$tmp/x" && tar -xzf "$tmp/site.tar.gz" -C "$tmp/x"
      cp -n "$tmp"/x/* . 2>/dev/null || true   # never overwrites local files
    else
      # Backups made before archives: a plain folder.
      rc copy "$remote/latest" . --max-depth 1 --ignore-existing \
        --include existing_imports.tf --include existing.generated.tf \
        --include '*.auto.tfvars.json' --include site.auto.tfvars --include 'terraform.tfstate*'
    fi
    echo "restored missing site files from $remote/latest" ;;
  *) echo "usage: $0 backup|restore" >&2; exit 2 ;;
esac
