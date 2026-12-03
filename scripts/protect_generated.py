#!/usr/bin/env python3
"""Harden existing.generated.tf (output of `tofu plan -generate-config-out`).

For every generated resource it:
  * adds lifecycle { prevent_destroy = true, ignore_changes = all } so OpenTofu
    can import and track the object but never modify or delete it;
  * replaces secret literals (Wi-Fi passphrases, x_* fields, passwords) with
    "REDACTED". Safe because ignore_changes = all means the value in config is
    never sent; the real value only lives in the encrypted state.

Usage: python3 scripts/protect_generated.py existing.generated.tf
"""
import re
import sys

SECRET = re.compile(r'^(\s*)(passphrase|password|x_[a-z0-9_]+)(\s*=\s*)"(?:[^"\\]|\\.)*"\s*$')
LIFECYCLE = (
    "  # Imported read-only by scripts/protect_generated.py. To start managing\n"
    "  # this object, move it to a real .tf file and narrow ignore_changes.\n"
    "  lifecycle {\n    prevent_destroy = true\n    ignore_changes  = all\n  }\n"
)


def main(path):
    out, depth, in_res, n_res, n_secret, has_lc = [], 0, False, 0, 0, False
    for line in open(path).read().splitlines(keepends=True):
        m = SECRET.match(line.rstrip("\n"))
        if m and in_res:
            line = f'{m.group(1)}{m.group(2)}{m.group(3)}"REDACTED"\n'
            n_secret += 1
        stripped = line.strip()
        if depth == 0 and stripped.startswith("resource ") and stripped.endswith("{"):
            in_res, has_lc = True, False
        if in_res and "prevent_destroy" in line:
            has_lc = True
        opens, closes = line.count("{"), line.count("}")
        if in_res and depth + opens - closes == 0 and closes:
            if not has_lc:
                out.append(LIFECYCLE)
            n_res += 1
            in_res = False
        depth += opens - closes
        out.append(line)
    open(path, "w").write("".join(out))
    print(f"{path}: protected {n_res} resources, redacted {n_secret} secret values")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "existing.generated.tf")
