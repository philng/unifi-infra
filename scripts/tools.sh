#!/usr/bin/env bash
# Install the pinned shared tools into .tools/bin (gitignored; mise.toml puts
# it on PATH): bws-kit (Bitwarden helpers) and drive-backup (encrypted Drive
# backups). bws and rclone themselves come from mise.toml. Safe to rerun: an
# installed version is left alone. To upgrade, change a version and both
# checksums here (from the release page and the tag's install.sh).
set -euo pipefail
cd "$(dirname "$0")/.."

# name version archive-sha256 install.sh-sha256 skip-flag (bws and rclone are pinned in mise.toml)
TOOLS="
bws-kit 0.1.0 3ca7e90e54b5333c5d8f9097cd1102ff9993213ca2efa989d754d0d3d4ad67e9 a8099481dc9a2b0907152c39a8de8be3c3ba39776a9ae94ecab55ca41b3d0e40 --no-bws
drive-backup 0.1.0 9faa8e5c697594a3e4df0e6ebdfd228896d52317e60b0e615b8071a04369c523 433c1d15a577b3a0da4845bb7f9067d8c9ae58d48c731fb0381eec6a3189e6ef --no-rclone
"
bin="$PWD/.tools/bin"
sha256() { if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1; }
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT

while read -r name version sum isum skip; do
  [ -n "$name" ] || continue
  if [ "$("$bin/$name" --version 2>/dev/null)" = "$name $version" ]; then
    echo "$name $version: installed"
    continue
  fi
  curl -fsSL -o "$tmp/install.sh" "https://raw.githubusercontent.com/philng/$name/v$version/install.sh"
  [ "$(sha256 "$tmp/install.sh")" = "$isum" ] || { echo "FAIL: $name install.sh checksum mismatch" >&2; exit 1; }
  up=$(printf '%s' "$name" | tr '[:lower:]-' '[:upper:]_')
  env "${up}_BIN=$bin" "${up}_HOME=$PWD/.tools/share/$name" sh "$tmp/install.sh" "$version" --sha256 "$sum" "$skip" |
    grep -v -e 'to your PATH' -e '^Next: install bws-kit' || true
  [ "$("$bin/$name" --version 2>/dev/null)" = "$name $version" ] || { echo "FAIL: $name $version didn't install" >&2; exit 1; }
done <<<"$TOOLS"
