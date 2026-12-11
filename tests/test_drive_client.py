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


class Signin(unittest.TestCase):
    def test_uses_own_client_and_replaces_only_token(self):
        existing = {"RCLONE_CONFIG_GDRIVE_CLIENT_ID": {"id": "1", "value": "x.apps.googleusercontent.com"},
                    "RCLONE_CONFIG_GDRIVE_CLIENT_SECRET": {"id": "2", "value": "s"},
                    "RCLONE_CONFIG_GDRIVE_TOKEN": {"id": "3", "value": "old"}}
        with mock.patch.object(drive_client, "drive_token", return_value="{}") as tok, \
                mock.patch.object(drive_client, "bws") as bws:
            got = drive_client.signin(existing, "proj")
        tok.assert_called_once_with("x.apps.googleusercontent.com", "s", rerun="mise run secrets:drive-signin")
        bws.assert_called_once_with("secret", "edit", "3", "--value", "{}", "--output", "none")
        self.assertEqual(got, "RCLONE_CONFIG_GDRIVE_TOKEN updated")

    def test_builtin_client(self):
        with mock.patch.object(drive_client, "drive_token", return_value="{}") as tok, \
                mock.patch.object(drive_client, "bws"):
            drive_client.signin({"RCLONE_CONFIG_GDRIVE_TOKEN": {"id": "3"}}, "proj")
        tok.assert_called_once_with(None, None, rerun="mise run secrets:drive-signin")

    def test_half_a_client_stops(self):
        with mock.patch.object(drive_client, "drive_token") as tok, self.assertRaises(SystemExit):
            drive_client.signin({"RCLONE_CONFIG_GDRIVE_CLIENT_ID": {"id": "1", "value": "x"}}, "proj")
        tok.assert_not_called()


class ClientId(unittest.TestCase):
    def test_shape(self):
        self.assertTrue(drive_client.looks_like_client_id("123-abc.apps.googleusercontent.com"))
        self.assertFalse(drive_client.looks_like_client_id("GOCSPX-secret"))


if __name__ == "__main__":
    unittest.main()
