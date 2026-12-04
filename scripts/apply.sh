#!/usr/bin/env bash
# mise run apply [-- "note"]: snapshot the controller (named with the note, or
# with what the plan changes), apply exactly the plan saved by `mise run plan`,
# then back up the site files. The apply doesn't run if the snapshot fails.
set -euo pipefail
cd "$(dirname "$0")/.."
./bin/tf-env python3 scripts/snapshot.py --plan tfplan --note "${*:-}"
./bin/tf apply tfplan
./bin/tf-env scripts/site_sync.sh backup || echo 'WARNING: site backup to Drive failed; local files kept'
