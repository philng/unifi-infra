"""Offline tests for scripts/snapshot.py naming (no controller, no tofu)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import snapshot as sn  # noqa: E402

PLAN = {"resource_changes": [
    {"address": "unifi_network.this[\"iot\"]", "change": {"actions": ["update"]}},
    {"address": "unifi_wlan.this[\"guest\"]", "change": {"actions": ["create"]}},
    {"address": "unifi_wlan.this[\"iot\"]", "change": {"actions": ["create"]}},
    {"address": "unifi_firewall_zone_policy.this[\"a\"]", "change": {"actions": ["delete", "create"]}},
    {"address": "data.unifi_network.x", "change": {"actions": ["read"]}},
    {"address": "unifi_network.this[\"guest\"]", "change": {"actions": ["no-op"]}},
]}


class Naming(unittest.TestCase):
    def test_slug(self):
        self.assertEqual(sn.slug("Move Apple TV -> Trusted!"), "move-apple-tv-trusted")
        self.assertEqual(sn.slug(""), "")
        self.assertLessEqual(len(sn.slug("word " * 40)), 48)
        self.assertFalse(sn.slug("word " * 40).endswith("-"))

    def test_plan_changes(self):
        c = sn.plan_changes(PLAN)
        self.assertEqual([len(c[k]) for k in ("add", "change", "replace", "destroy")], [2, 1, 1, 0])

    def test_describe(self):
        c = sn.plan_changes(PLAN)
        self.assertEqual(sn.describe("", 4, c), "stage4-apply-2add-1chg-1repl")
        self.assertEqual(sn.describe("Apple TV to Trusted", 4, c), "stage4-apple-tv-to-trusted")
        self.assertEqual(sn.describe("", 4, None), "stage4-manual")
        self.assertEqual(sn.describe("", 4, None, applying=True), "stage4-apply")
        self.assertEqual(sn.describe("!!!", 4, None), "stage4-manual")
        self.assertEqual(sn.describe("", None, sn.plan_changes({})), "apply-nochange")

    def test_stage(self):
        with tempfile.NamedTemporaryFile("w", suffix=".tfvars", delete=False) as f:
            f.write('lan_prefix = "192.168"\nstage = 3\n')
        try:
            self.assertEqual(sn.current_stage(f.name), 3)
        finally:
            os.remove(f.name)
        self.assertIsNone(sn.current_stage("/nonexistent"))

    def test_note_text(self):
        t = sn.note_text("20261204T000000Z", "a note", 4, sn.plan_changes(PLAN))
        self.assertIn("Note: a note", t)
        self.assertIn("1 to replace", t)
        self.assertIn('unifi_wlan.this["guest"]', t)


class Main(unittest.TestCase):
    def test_upload_name_is_the_snapshot_name(self):
        """Regression: a loop variable once overwrote the name, so every upload was policies.tar.gz."""
        class FakeClient:
            v1, v2 = "/v1", "/v2"

            def get(self, path):
                return []

            def post(self, path, body):
                raise RuntimeError("no backups in tests")

        uploads = []
        with tempfile.TemporaryDirectory() as d:
            argv, client, upload = sys.argv, sn.Client, sn.upload
            sys.argv = ["snapshot.py", "--out-dir", d, "--note", "name test", "--allow-no-unf"]
            sn.Client, sn.upload = FakeClient, lambda folder, name: uploads.append((folder, name))
            try:
                sn.main()
            finally:
                sys.argv, sn.Client, sn.upload = argv, client, upload
            self.assertEqual(len(uploads), 1)
            folder, name = uploads[0]
            self.assertRegex(name, r"^\d{8}T\d{6}Z-(stage\d-)?name-test$")
            self.assertEqual(os.path.basename(folder), name)
            self.assertTrue(os.path.exists(os.path.join(folder, "policies.json")))


if __name__ == "__main__":
    unittest.main()
