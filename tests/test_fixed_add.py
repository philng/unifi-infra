"""Offline tests for scripts/fixed_add.py (no controller)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import fixed_add as f  # noqa: E402

LINE = '  pve = { network = "default", host = 211, mac = "aa:bb:cc:00:00:01" }'


class AddLine(unittest.TestCase):
    def test_new_block(self):
        self.assertEqual(f.add_line('haos = { zone = "iot" }\n', "pve", LINE),
                         'haos = { zone = "iot" }\n\nfixed_clients = {\n' + LINE + "\n}\n")
        self.assertEqual(f.add_line("", "pve", LINE), "\nfixed_clients = {\n" + LINE + "\n}\n")

    def test_existing_block(self):
        text = 'fixed_clients = {\n  files = { network = "homelab", host = 20, mac = "aa:bb:cc:00:00:02" }\n}\nx = 1\n'
        out = f.add_line(text, "pve", LINE)
        self.assertEqual(out.splitlines()[2], LINE)
        self.assertTrue(out.endswith("}\nx = 1\n"))

    def test_refuses_duplicate(self):
        self.assertIsNone(f.add_line("fixed_clients = {\n" + LINE + "\n}\n", "pve", LINE))

    def test_entry_and_find(self):
        self.assertEqual(f.entry("pve", "default", 211, "AA:BB:CC:00:00:01"), LINE)
        clients = [{"hostname": "dangerface"}, {"name": "dangerface-vm"}, {"name": "tv"}]
        self.assertEqual(len(f.find(clients, r"^dangerface\b")), 2)
        self.assertEqual(len(f.find(clients, r"^dangerface$")), 1)


if __name__ == "__main__":
    unittest.main()
