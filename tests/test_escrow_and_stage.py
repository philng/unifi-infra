"""Offline tests for secrets_escrow.py and set_stage.py (no bw, bws or network)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import secrets_escrow as e  # noqa: E402
import set_stage  # noqa: E402

VALUES = {"TF_VAR_state_passphrase": "s", "UNIFI_BACKUP_PASSWORD": "p", "UNIFI_BACKUP_SALT": "t"}


class Escrow(unittest.TestCase):
    def test_new_item_is_secure_note_with_hidden_fields(self):
        item = e.new_item({"type": 1, "name": "x", "login": {}}, VALUES)
        self.assertEqual((item["type"], item["name"], item["login"]), (2, e.NOTE_NAME, None))
        self.assertEqual({f["name"]: (f["value"], f["type"]) for f in item["fields"]},
                         {k: (v, 1) for k, v in VALUES.items()})

    def test_up_to_date_and_update_keeps_user_fields(self):
        item = e.new_item({}, VALUES)
        self.assertTrue(e.up_to_date(item, VALUES))
        changed = dict(VALUES, UNIFI_BACKUP_SALT="t2")
        self.assertFalse(e.up_to_date(item, changed))
        item["fields"].append({"name": "mine", "value": "keep", "type": 0})
        new = e.updated(item, changed)
        self.assertTrue(e.up_to_date(new, changed))
        self.assertIn({"name": "mine", "value": "keep", "type": 0}, new["fields"])
        self.assertEqual(len(new["fields"]), 4)

    def test_find_note_ignores_other_items(self):
        note = {"name": e.NOTE_NAME, "type": 2}
        self.assertIs(e.find_note([{"name": e.NOTE_NAME, "type": 1}, note, {"name": "other", "type": 2}]), note)
        self.assertIsNone(e.find_note([]))

    def test_fingerprint_changes_with_values(self):
        self.assertNotEqual(e.fingerprint(VALUES), e.fingerprint(dict(VALUES, UNIFI_BACKUP_SALT="x")))


class Stage(unittest.TestCase):
    def test_set_stage(self):
        self.assertEqual(set_stage.set_stage("", 1), "stage = 1\n")
        self.assertEqual(set_stage.set_stage('haos = { zone = "iot" }\n', 2),
                         'haos = { zone = "iot" }\nstage = 2\n')
        self.assertEqual(set_stage.set_stage("stage = 1\nx = 1\n", 3), "stage = 3\nx = 1\n")


if __name__ == "__main__":
    unittest.main()
