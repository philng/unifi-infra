"""Offline tests for scripts/snapshot.py naming (no controller, no tofu)."""
import os
import sys
import tempfile
import unittest
from unittest import mock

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


class Prune(unittest.TestCase):
    NAMES = [f"2026120{d}T100000Z-apply" for d in range(1, 9)]

    def test_keeps_newest_and_unuploaded(self):
        uploaded = {f"{n}.tar.gz" for n in self.NAMES if n != "20261201T100000Z-apply"}
        delete, stay = sn.prune_plan(self.NAMES + ["notes", "site"], uploaded, keep=5)
        self.assertEqual(sorted(delete), ["20261202T100000Z-apply", "20261203T100000Z-apply"])
        self.assertEqual(stay, ["20261201T100000Z-apply"])

    def test_keep_zero_or_few(self):
        self.assertEqual(sn.prune_plan(self.NAMES, set(), keep=0), ([], []))
        self.assertEqual(sn.prune_plan(self.NAMES[:3], {f"{n}.tar.gz" for n in self.NAMES}, keep=5), ([], []))

    def test_prune_deletes_only_uploaded(self):
        with tempfile.TemporaryDirectory() as d:
            for n in self.NAMES:
                os.makedirs(os.path.join(d, n))
            listing = "\n".join(f"{n}.tar.gz" for n in self.NAMES[1:]) + "\n"
            run = lambda *a, **k: type("R", (), {"returncode": 0, "stdout": listing})()  # noqa: E731
            with mock.patch.object(sn, "remote_ready", return_value=True), \
                    mock.patch.object(sn.subprocess, "run", side_effect=run):
                sn.prune(d, 5)
            self.assertEqual(sorted(os.listdir(d)), [self.NAMES[0]] + self.NAMES[3:])

    def test_prune_without_remote_keeps_all(self):
        with tempfile.TemporaryDirectory() as d:
            for n in self.NAMES:
                os.makedirs(os.path.join(d, n))
            with mock.patch.object(sn, "remote_ready", return_value=False):
                sn.prune(d, 2)
            self.assertEqual(len(os.listdir(d)), 8)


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
        self.assertEqual(sn.describe("", c), "apply-2add-1chg-1repl")
        self.assertEqual(sn.describe("Apple TV to Trusted", c), "apple-tv-to-trusted")
        self.assertEqual(sn.describe("", None), "manual")
        self.assertEqual(sn.describe("", None, applying=True), "apply")
        self.assertEqual(sn.describe("!!!", None), "manual")
        self.assertEqual(sn.describe("", sn.plan_changes({})), "apply-nochange")

    def test_note_text(self):
        t = sn.note_text("20261204T000000Z", "a note", sn.plan_changes(PLAN))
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
            self.assertRegex(name, r"^\d{8}T\d{6}Z-name-test$")
            self.assertEqual(os.path.basename(folder), name)
            self.assertTrue(os.path.exists(os.path.join(folder, "policies.json")))


if __name__ == "__main__":
    unittest.main()
