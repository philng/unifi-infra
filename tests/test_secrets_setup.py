"""Offline tests for scripts/secrets_setup.py (no bws or network)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import secrets_setup  # noqa: E402

class WifiPass(unittest.TestCase):
    def test_four_lowercase_words(self):
        parts = secrets_setup.wifi_pass().split("-")
        self.assertEqual(len(parts), 4)
        self.assertTrue(all(p.isalpha() and p.islower() for p in parts))

    def test_wordlist_is_complete(self):
        self.assertEqual(len(set(secrets_setup.words())), 7772)


class RotateWifi(unittest.TestCase):
    def test_edits_existing_and_creates_missing(self):
        from unittest import mock
        existing = {"TF_VAR_wifi_passphrase_iot": {"id": "i"}, "TF_VAR_wifi_passphrase_guest": {"id": "g"}}
        with mock.patch.object(secrets_setup, "bws") as bws, mock.patch("builtins.print"):
            secrets_setup.rotate_wifi(existing, "proj", dry_run=False)
        calls = [c.args for c in bws.call_args_list]
        self.assertEqual([c[:3] for c in calls[:2]], [("secret", "edit", "i"), ("secret", "edit", "g")])
        self.assertEqual(calls[2][:3], ("secret", "create", "WIFI_PPSK_CAMERAS"))


class RotateTrusted(unittest.TestCase):
    def test_edits_only_the_trusted_secret_with_five_words(self):
        from unittest import mock
        existing = {"TF_VAR_wifi_passphrase_trusted": {"id": "t"}, "TF_VAR_wifi_passphrase_iot": {"id": "i"}}
        with mock.patch.object(secrets_setup, "bws") as bws, mock.patch("builtins.print") as out:
            secrets_setup.rotate_trusted(existing, dry_run=False)
        self.assertEqual(len(bws.call_args_list), 1)
        args = bws.call_args.args
        self.assertEqual(args[:3], ("secret", "edit", "t"))
        value = args[args.index("--value") + 1]
        self.assertEqual(len(value.split("-")), 5)
        printed = " ".join(str(a) for c in out.call_args_list for a in c.args)
        self.assertNotIn(value, printed)

    def test_dry_run_changes_nothing(self):
        from unittest import mock
        with mock.patch.object(secrets_setup, "bws") as bws, mock.patch("builtins.print"):
            secrets_setup.rotate_trusted({"TF_VAR_wifi_passphrase_trusted": {"id": "t"}}, dry_run=True)
        bws.assert_not_called()

    def test_missing_secret_is_not_created(self):
        from unittest import mock
        with mock.patch.object(secrets_setup, "bws") as bws, self.assertRaises(SystemExit):
            secrets_setup.rotate_trusted({}, dry_run=False)
        bws.assert_not_called()


if __name__ == "__main__":
    unittest.main()
