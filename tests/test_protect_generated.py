"""protect_generated.py on a realistic `-generate-config-out` file.

The fixture has every attribute the generator writes, including the empty
WAN/IPv6-PD/VPN/WireGuard fields that made the provider reject the stage-0
plan. With tofu on PATH (CI, `mise run test`) the result is also checked with
`tofu validate` against the real provider. Nothing here talks to a controller.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import protect_generated  # noqa: E402

FIXTURE = os.path.join(HERE, "fixtures", "existing.generated.tf.in")
PROVIDER = 'terraform {\n  required_providers {\n    unifi = { source = "filipowm/unifi", version = "~> 1.1.0" }\n  }\n}\n'


class ProtectGenerated(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "existing.generated.tf")
        shutil.copy(FIXTURE, self.path)
        protect_generated.main(self.path)
        self.text = open(self.path).read()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def test_every_resource_is_read_only(self):
        n = len(re.findall(r"(?m)^resource ", self.text))
        self.assertEqual(n, 4)
        self.assertEqual(self.text.count("prevent_destroy = true"), n)
        self.assertEqual(self.text.count("ignore_changes  = all"), n)

    def test_no_empty_or_secret_attributes_left(self):
        # Nested blocks are kept as-is: their members can be required, and 0 is
        # a real value there (start_hour = 0 is midnight).
        self.assertIn("    start_hour   = 0\n", self.text)
        outside_blocks = re.sub(r"(?ms)^  schedule \{.*?^  \}\n", "", self.text)
        for line in outside_blocks.splitlines():
            self.assertNotRegex(line, r'^\s*[a-z0-9_]+\s*=\s*(""|0|\[\]|\{\}|null)\s*$')
            self.assertNotRegex(line, r"^\s*(passphrase|password|x_[a-z0-9_]+)\s*=")
        self.assertIn('subnet = "192.168.1.1/24"', self.text)  # real values kept
        self.assertIn('zone_id = "60cccccccccccccccccccccc"', self.text)  # nested objects kept

    def test_idempotent(self):
        protect_generated.main(self.path)
        self.assertEqual(open(self.path).read(), self.text)

    @unittest.skipUnless(shutil.which("tofu"), "tofu not on PATH")
    def test_real_provider_accepts_it(self):
        with open(os.path.join(self.dir, "versions.tf"), "w") as f:
            f.write(PROVIDER)
        env = dict(os.environ, TF_IN_AUTOMATION="1")
        for cmd in (["tofu", "init", "-backend=false", "-input=false"], ["tofu", "validate", "-no-color"]):
            r = subprocess.run(cmd, cwd=self.dir, capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, f"{' '.join(cmd)}:\n{r.stdout}{r.stderr}")


class Unprotected(unittest.TestCase):
    @unittest.skipUnless(shutil.which("tofu"), "tofu not on PATH")
    def test_fixture_reproduces_the_provider_errors(self):
        """Guards the fixture: unprocessed, the provider must reject it."""
        d = tempfile.mkdtemp()
        try:
            shutil.copy(FIXTURE, os.path.join(d, "existing.generated.tf"))
            with open(os.path.join(d, "versions.tf"), "w") as f:
                f.write(PROVIDER)
            subprocess.run(["tofu", "init", "-backend=false", "-input=false"], cwd=d, capture_output=True, check=True)
            r = subprocess.run(["tofu", "validate", "-no-color"], cwd=d, capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("wan_gateway", r.stdout + r.stderr)
        finally:
            shutil.rmtree(d)


if __name__ == "__main__":
    unittest.main()
