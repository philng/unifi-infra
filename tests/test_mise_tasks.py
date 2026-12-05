"""mise.toml sanity: every task that runs a Python script runs exactly one."""
import os
import re
import tomllib
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")


class Tasks(unittest.TestCase):
    def test_one_script_per_run(self):
        with open(os.path.join(ROOT, "mise.toml"), "rb") as f:
            tasks = tomllib.load(f)["tasks"]
        for name, task in tasks.items():
            runs = task.get("run", [])
            for run in [runs] if isinstance(runs, str) else runs:
                if "py_compile" in run:
                    continue
                scripts = re.findall(r"scripts/\w+\.py", run)
                self.assertLessEqual(len(scripts), 1, f"task {name} runs several scripts: {run}")
                for s in scripts:
                    self.assertTrue(os.path.exists(os.path.join(ROOT, s)), f"task {name}: {s} missing")


if __name__ == "__main__":
    unittest.main()
