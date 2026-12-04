#!/usr/bin/env python3
"""Harden existing.generated.tf (output of `tofu plan -generate-config-out`).

For every generated resource it:
  * adds lifecycle { prevent_destroy = true, ignore_changes = all } so OpenTofu
    can import and track the object but never modify or delete it;
  * removes secret attributes (Wi-Fi passphrases, x_* fields, passwords), so
    no secret is written to disk in plain text;
  * removes attributes the generator wrote as empty or zero ("", 0, [], {},
    null). For a LAN those are the unused WAN, IPv6-PD, VPN and WireGuard
    fields, and the provider's validators reject them (e.g. "expected
    wan_gateway to contain a valid IPv4 address, got:").

Both removals are safe because ignore_changes = all means config values are
never sent to the controller: the real values stay in the encrypted state.
Rerunning is idempotent, and it also fixes files hardened by older versions
(which wrote "REDACTED" placeholders that some validators reject).

Usage: python3 scripts/protect_generated.py existing.generated.tf
"""
import re
import sys

SECRET = re.compile(r'^\s*(passphrase|password|x_[a-z0-9_]+)\s*=\s*("(?:[^"\\]|\\.)*"|null)\s*$')
EMPTY = re.compile(r'^\s*[a-z0-9_]+\s*=\s*(""|0|\[\]|\{\}|null)\s*$')
LIFECYCLE = (
    "  # Imported read-only by scripts/protect_generated.py. To start managing\n"
    "  # this object, move it to a real .tf file and narrow ignore_changes.\n"
    "  lifecycle {\n    prevent_destroy = true\n    ignore_changes  = all\n  }\n"
)


def main(path):
    with open(path) as f:
        lines = f.read().splitlines(keepends=True)
    out, n_res, n_secret, n_empty, has_lc = [], 0, 0, 0, False
    # Open braces inside the current resource: "object" for `attr = {` (an
    # attribute value, whose empty members are optional) and "block" for
    # `name {` (a nested block like schedule, whose members may be required,
    # so they're kept). Empty attributes are dropped only at the resource's top
    # level or inside objects.
    stack, in_res = [], False
    for line in lines:
        bare = line.rstrip("\n")
        stripped = bare.strip()
        if not in_res:
            if stripped.startswith("resource ") and stripped.endswith("{"):
                in_res, has_lc, stack = True, False, []
            out.append(line)
            continue
        if SECRET.match(bare):
            n_secret += 1
            continue
        if EMPTY.match(bare) and "block" not in stack:
            n_empty += 1
            continue
        if "prevent_destroy" in line:
            has_lc = True
        for ch in stripped:
            if ch == "{":
                stack.append("object" if re.match(r"^[a-z0-9_]+\s*=", stripped) else "block")
            elif ch == "}":
                if not stack:  # end of the resource
                    if not has_lc:
                        out.append(LIFECYCLE)
                    n_res += 1
                    in_res = False
                    break
                stack.pop()
        out.append(line)
    with open(path, "w") as f:
        f.write("".join(out))
    print(f"{path}: protected {n_res} resources, removed {n_secret} secret and {n_empty} empty attributes")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "existing.generated.tf")
