#!/usr/bin/env python3
"""Fail if anything that identifies the network or a secret is tracked in git.

The repo must stay safe to publish. Run by `mise run check` (and CI):
  * site files (imports, generated config, discovered IDs/MACs) must be untracked
  * no real MAC addresses (only the documented aa:bb:cc:… placeholders)
  * no literal Wi-Fi passphrases, API keys, tokens or private keys
  * no names from this site: when run where the site files exist, the device
    names in site.auto.tfvars (fixed_clients keys and labels) and the SSID
    (TF_VAR_ssid_base, if set) must not appear in tracked files. CI has no site
    files, so this part only runs locally.
"""
import os
import re
import subprocess
import sys

FORBIDDEN_FILES = re.compile(
    r"(^|/)(existing_imports\.tf|existing\.generated(\.new)?\.tf|[^/]*\.auto\.tfvars\.json|site\.auto\.tfvars"
    r"|[^/]*\.tfstate(\..*)?|[^/]*\.unf|bws\.env|\.env(\..*)?)$")
MAC = re.compile(r"\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b", re.I)
MAC_OK = re.compile(r"^(aa[:-]bb[:-]cc|00[:-]00[:-]00)", re.I)
SECRET = [
    (re.compile(r'\b(passphrase|password|api_key|x_[a-z_]+)\s*=\s*"(?!REDACTED")[^"$\s]{4,}"', re.I), "literal secret value"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "private key"),
    (re.compile(r"\b0\.[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.[A-Za-z0-9]{20,}"), "Bitwarden access token"),
    (re.compile(r'"(access|refresh)_token"\s*:\s*"[^"]{20,}"'), "OAuth token"),
]
ALLOW_SECRET_FILES = {"tests/plan.tftest.hcl"}  # dummy values for the mocked provider
SKIP_NAME_FILES = re.compile(r"^scripts/wordlists/")  # dictionary words, not site data
# Generic names that are fine in docs and examples even when a device uses them.
GENERIC_NAMES = {"files", "adguard", "homeassistant", "caseta", "proxmox", "printer", "server", "router",
                 "switch", "camera", "cameras", "doorbell", "homebase", "default", "trusted", "homelab", "guest"}


def site_names(site_file="site.auto.tfvars", env=os.environ):
    """Names that identify this site, from the local site files (empty in CI)."""
    names = set()
    try:
        text = open(site_file, encoding="utf-8").read()
    except OSError:
        text = ""
    m = re.search(r"(?ms)^\s*fixed_clients\s*=\s*\{(.*)", text)
    if m:
        names |= set(re.findall(r"(?m)^\s*([a-z0-9][a-z0-9-]*)\s*=\s*\{", m.group(1)))
        names |= {w for lbl in re.findall(r'label\s*=\s*"([^"]+)"', m.group(1)) for w in re.findall(r"[A-Za-z0-9-]+", lbl)}
    if env.get("TF_VAR_ssid_base"):
        names.add(env["TF_VAR_ssid_base"])
    return {n for n in names if len(n) >= 5 and n.lower() not in GENERIC_NAMES}


def main():
    files = subprocess.run(["git", "ls-files", "-z"], capture_output=True, text=True, check=True).stdout.split("\0")
    problems = []
    names = site_names()
    name_rx = re.compile(r"(?<![A-Za-z0-9])(" + "|".join(map(re.escape, sorted(names))) + r")(?![A-Za-z0-9])", re.I) if names else None
    for f in filter(None, files):
        if FORBIDDEN_FILES.search(f):
            problems.append(f"{f}: site/secret file must not be committed (it is gitignored)")
            continue
        try:
            text = open(f, encoding="utf-8").read()
        except (UnicodeDecodeError, FileNotFoundError):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            for m in MAC.finditer(line):
                if not MAC_OK.match(m.group(0)):
                    problems.append(f"{f}:{n}: real-looking MAC address {m.group(0)}")
            if name_rx and not SKIP_NAME_FILES.search(f) and (hit := name_rx.search(line)):
                problems.append(f"{f}:{n}: name from this site's files ({hit.group(1)}): use a placeholder")
            if f not in ALLOW_SECRET_FILES:
                for rx, what in SECRET:
                    if rx.search(line):
                        problems.append(f"{f}:{n}: {what}")
    for p in problems:
        print(p)
    print(f"public-safety check: {len(problems)} problem(s) in {len([f for f in files if f])} tracked files")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
