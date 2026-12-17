"""bin/bws-creds token: an exported BWS_ACCESS_TOKEN wins over the saved one, so
saving a new token must not report success while an old one is still exported."""
import os
import subprocess
import tempfile
import unittest

BWS_CREDS = os.path.join(os.path.dirname(__file__), "..", "bin", "bws-creds")


def run_token(new, exported=None):
    with tempfile.TemporaryDirectory() as d:
        for name, body in {
            "security": "exit 0\n",  # stands in for the macOS Keychain: accepts the save
            "bws": "exit 0\n",       # Bitwarden accepts any token
        }.items():
            path = os.path.join(d, name)
            with open(path, "w") as f:
                f.write("#!/bin/sh\n" + body)
            os.chmod(path, 0o755)
        env = {k: v for k, v in os.environ.items() if k != "BWS_ACCESS_TOKEN"}
        env.update(PATH=d + os.pathsep + env["PATH"], BWS_PROJECT_ID="p", XDG_CONFIG_HOME=d)
        if exported is not None:
            env["BWS_ACCESS_TOKEN"] = exported
        return subprocess.run(["bash", BWS_CREDS, "token"], input=new + "\n",
                              capture_output=True, text=True, env=env)


class Token(unittest.TestCase):
    def test_saves_and_checks(self):
        r = run_token("new-token")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Bitwarden accepts it.", r.stdout)
        self.assertNotIn("exported", r.stderr)

    def test_warns_when_old_token_exported(self):
        r = run_token("new-token", exported="old-token")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unset BWS_ACCESS_TOKEN", r.stderr)

    def test_same_token_exported_is_fine(self):
        r = run_token("new-token", exported="new-token")
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
