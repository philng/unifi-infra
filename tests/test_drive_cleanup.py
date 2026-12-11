"""Offline tests for scripts/drive_cleanup.py (no bws, drive-backup or network)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import drive_cleanup as dc  # noqa: E402

SECRETS = {k: {"id": k.lower(), "value": v} for k, v in {
    "UNIFI_BACKUP_PASSWORD": "pw", "UNIFI_BACKUP_SALT": "salt", "RCLONE_CONFIG_GDRIVE_TOKEN": "{}",
    "RCLONE_CONFIG_UNIFIBACKUP_PASSWORD": "obs", "TF_VAR_state_passphrase": "keep", "UNIFI_API": "keep"}.items()}


class Cleanup(unittest.TestCase):
    def test_only_drive_secrets(self):
        self.assertEqual(dc.leftovers(SECRETS), ["RCLONE_CONFIG_GDRIVE_TOKEN", "RCLONE_CONFIG_UNIFIBACKUP_PASSWORD",
                                                 "UNIFI_BACKUP_PASSWORD", "UNIFI_BACKUP_SALT"])

    def test_keys_must_match(self):
        same = {"DRIVE_BACKUP_PASSWORD": "pw", "DRIVE_BACKUP_SALT": "salt"}
        self.assertEqual(dc.mismatched(SECRETS, same.get), [])
        self.assertEqual(dc.mismatched(SECRETS, dict(same, DRIVE_BACKUP_SALT="other").get), ["UNIFI_BACKUP_SALT"])
        self.assertEqual(dc.mismatched(SECRETS, {}.get), ["UNIFI_BACKUP_PASSWORD", "UNIFI_BACKUP_SALT"])


if __name__ == "__main__":
    unittest.main()
