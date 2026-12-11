#!/usr/bin/env bash
# Back up / restore the site-specific files that are kept out of git
# (imports, generated config, discovered IDs/MACs, local overrides, and the
# already-encrypted OpenTofu state) to Drive with drive-backup (encrypted).
#   scripts/site_sync.sh backup    # site/<stamp>.tar.gz, copied to site/latest.tar.gz
#   scripts/site_sync.sh restore   # fills in missing local files only, never overwrites
# One archive per backup: Drive is slow per file, not per byte. The copy to
# latest happens on Drive's side. drive-backup reads its keys from Bitwarden
# and stops a stalled transfer itself (DRIVE_BACKUP_TIMEOUT in mise.toml).
set -euo pipefail
cd "$(dirname "$0")/.."
command -v drive-backup >/dev/null || { echo "FAIL: drive-backup not installed: run ./bootstrap.sh" >&2; exit 1; }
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
    echo "uploading site files ($(du -h "$tmp/site.tar.gz" | cut -f1)) to Drive ..."
    drive-backup put "$tmp/site.tar.gz" "site/$stamp.tar.gz" </dev/null ||
      { echo "FAIL: upload didn't finish; local files are unchanged. Retry: mise run site:backup (diagnose: mise run backup:check)" >&2; exit 1; }
    drive-backup cp "site/$stamp.tar.gz" site/latest.tar.gz </dev/null ||
      { echo "FAIL: updating latest.tar.gz didn't finish ($stamp.tar.gz is uploaded). Retry: mise run site:backup" >&2; exit 1; }
    echo "site files backed up to site/$stamp.tar.gz on Drive (encrypted)" ;;
  restore)
    tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
    drive-backup get site/latest.tar.gz "$tmp/site.tar.gz" </dev/null ||
      { echo "FAIL: couldn't download site/latest.tar.gz (diagnose: mise run backup:check)" >&2; exit 1; }
    mkdir "$tmp/x" && tar -xzf "$tmp/site.tar.gz" -C "$tmp/x"
    cp -n "$tmp"/x/* . 2>/dev/null || true   # never overwrites local files
    echo "restored missing site files from site/latest.tar.gz on Drive" ;;
  *) echo "usage: $0 backup|restore" >&2; exit 2 ;;
esac
