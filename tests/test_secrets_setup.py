"""Offline tests for scripts/secrets_setup.py (no bws, rclone or network)."""
import base64
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import secrets_setup  # noqa: E402

TOKEN = {"access_token": "ya29.fake", "token_type": "Bearer", "refresh_token": "1//fake",
         "expiry": "2026-01-01T00:00:00Z"}


def wrap(body):
    return f"Paste the following into your remote machine --->\n{body}\n<---End paste\n"


class ParseAuthorize(unittest.TestCase):
    def test_new_base64_format(self):
        # Shape captured from real rclone v1.71.2 `authorize drive` output.
        blob = base64.urlsafe_b64encode(json.dumps({"token": json.dumps(TOKEN)}).encode()).decode().rstrip("=")
        self.assertEqual(json.loads(secrets_setup.parse_authorize(wrap(blob))), TOKEN)

    def test_old_json_format(self):
        self.assertEqual(json.loads(secrets_setup.parse_authorize(wrap(json.dumps(TOKEN)))), TOKEN)

    def test_rejects_missing_or_garbage(self):
        for out in ("", "Waiting for code...", wrap("not-base64!!"), wrap(base64.b64encode(b'{"x":1}').decode())):
            self.assertIsNone(secrets_setup.parse_authorize(out), out)


if __name__ == "__main__":
    unittest.main()
