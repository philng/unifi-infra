#!/usr/bin/env python3
"""Set the rollout stage in site.auto.tfvars (gitignored), so `git pull` never
conflicts with your local stage. Usage: mise run stage -- <0-5>"""
import os
import re
import sys

PATH = os.path.join(os.path.dirname(__file__), "..", "site.auto.tfvars")


def set_stage(text, stage):
    line = f"stage = {stage}"
    if re.search(r"(?m)^\s*stage\s*=.*$", text):
        return re.sub(r"(?m)^\s*stage\s*=.*$", line, text, count=1)
    return (text.rstrip("\n") + "\n" if text.strip() else "") + line + "\n"


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in {"0", "1", "2", "3", "4", "5"}:
        sys.exit("usage: mise run stage -- <0-5>")
    try:
        with open(PATH) as f:
            text = f.read()
    except FileNotFoundError:
        text = ""
    with open(PATH, "w") as f:
        f.write(set_stage(text, int(sys.argv[1])))
    print(f"stage = {sys.argv[1]} (site.auto.tfvars). Next: mise run plan")


if __name__ == "__main__":
    main()
