# Working on this repo

- **Treat the repo as public.** Never commit anything that identifies the
  network or is secret: SSID names, MAC addresses, device names, controller
  IDs, public IPs, passwords, API keys, tokens, state, backups. Those live in
  Bitwarden Secrets Manager (secrets, `TF_VAR_ssid_base`) or in gitignored site
  files (`existing_imports.tf`, `existing.generated.tf`, `*.auto.tfvars.json`,
  `site.auto.tfvars`). The same applies to commit messages, PR titles and PR
  descriptions. Use placeholders like `<SSID>` and `aa:bb:cc:…` in examples.
- `mise run check` must pass (fmt, public-safety guard, tflint, validate,
  offline `tofu test`). `scripts/check_public_safe.py` is the guard; extend it
  rather than weaken it.
- Never apply against the controller. Changes ship as PRs; the owner runs
  `mise run plan` / `apply` / `verify`.
- Keep every existing resource protected (`prevent_destroy`); imported objects
  stay read-only (`ignore_changes = all`) unless deliberately adopted.
- CI stays least-privilege: `permissions: contents: read`, no secrets,
  third-party actions pinned to full commit SHAs.
- **The README is the single source of truth for the owner.** Every command or
  instruction given to the owner (in chat, PRs, or script output) must match
  the README exactly. If the steps change, update the README (and
  `bootstrap.sh` / `mise.toml` to match) first, then quote it. `./bootstrap.sh`
  is the one entry point for setup and must stay safe to rerun.
