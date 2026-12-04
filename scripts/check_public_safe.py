#!/usr/bin/env python3
"""Fail if anything that identifies the network or a secret is tracked in git.

The repo must stay safe to publish. Run by `mise run check` (and CI):
  * site files (imports, generated config, discovered IDs/MACs) must be untracked
  * no real MAC addresses (only the documented aa:bb:cc:… placeholders)
  * no literal Wi-Fi passphrases, API keys, tokens or private keys
"""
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


def main():
    files = subprocess.run(["git", "ls-files", "-z"], capture_output=True, text=True, check=True).stdout.split("\0")
    problems = []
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
