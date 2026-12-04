"""Offline tests for scripts/drive_client.py (no bws, rclone or network)."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import drive_client  # noqa: E402


class Put(unittest.TestCase):
    def test_edits_existing_secret_by_id(self):
        with mock.patch.object(drive_client, "bws") as bws:
            got = drive_client.put({"RCLONE_CONFIG_GDRIVE_TOKEN": {"id": "abc"}}, "proj",
                                   "RCLONE_CONFIG_GDRIVE_TOKEN", "{}")
        self.assertEqual(got, "updated")
        bws.assert_called_once_with("secret", "edit", "abc", "--value", "{}", "--output", "none")

    def test_creates_missing_secret_with_note(self):
        with mock.patch.object(drive_client, "bws") as bws:
            got = drive_client.put({}, "proj", "RCLONE_CONFIG_GDRIVE_CLIENT_ID", "x.apps.googleusercontent.com")
        self.assertEqual(got, "created")
        args = bws.call_args.args
        self.assertEqual(args[:5], ("secret", "create", "RCLONE_CONFIG_GDRIVE_CLIENT_ID",
                                    "x.apps.googleusercontent.com", "proj"))
        self.assertIn("--note", args)


class ClientId(unittest.TestCase):
    def test_shape(self):
        self.assertTrue(drive_client.looks_like_client_id("123-abc.apps.googleusercontent.com"))
        self.assertFalse(drive_client.looks_like_client_id("GOCSPX-secret"))


if __name__ == "__main__":
    unittest.main()
