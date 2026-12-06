"""Offline tests for scripts/fixed_add.py (no controller)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import fixed_add as f  # noqa: E402

LINE = '  pve = { network = "default", host = 211, mac = "aa:bb:cc:00:00:01" }'
FILES = '  files = { network = "homelab", host = 20, mac = "aa:bb:cc:00:00:02" }'


class AddLine(unittest.TestCase):
    def test_new_block(self):
        self.assertEqual(f.add_line('haos = { zone = "iot" }\n', "pve", LINE),
                         ('haos = { zone = "iot" }\n\nfixed_clients = {\n' + LINE + "\n}\n", "added"))
        self.assertEqual(f.add_line("", "pve", LINE)[0], "\nfixed_clients = {\n" + LINE + "\n}\n")

    def test_existing_block(self):
        text = "fixed_clients = {\n" + FILES + "\n}\nx = 1\n"
        out, status = f.add_line(text, "pve", LINE)
        self.assertEqual((out, status), ("fixed_clients = {\n" + FILES + "\n" + LINE + "\n}\nx = 1\n", "added"))

    def test_replaces_placeholder_entry(self):
        old = '  pve = { network = "default", host = 5, mac = "aa:bb:cc:dd:ee:ff", label = "x" } # from the README'
        out, status = f.add_line("fixed_clients = {\n" + old + "\n" + FILES + "\n}\n", "pve", LINE)
        kept = LINE[:-2] + ', label = "x" }'
        self.assertEqual((out, status), ("fixed_clients = {\n" + kept + "\n" + FILES + "\n}\n", "replaced"))

    def test_unchanged(self):
        text = "fixed_clients = {\n" + LINE + "\n}\n"
        self.assertEqual(f.add_line(text, "pve", LINE), (text, "unchanged"))

    def test_empty_block_and_odd_layouts(self):
        self.assertEqual(f.add_line("fixed_clients = {}\n", "pve", LINE)[0], "fixed_clients = {\n" + LINE + "\n}\n")
        indented = "  fixed_clients = {\n  " + FILES + "\n  }\n"
        out, _ = f.add_line(indented, "pve", LINE)
        self.assertTrue(out.endswith(LINE + "\n  }\n"))
        same_line = "fixed_clients = {\n" + FILES + " }\n"
        out, _ = f.add_line(same_line, "pve", LINE)
        self.assertIn(LINE + "\n}", out)
        with_comment = "# fixed_clients = { not this }\nfixed_clients = {\n  # a } in a comment\n" + FILES + "\n}\n"
        out, _ = f.add_line(with_comment, "pve", LINE)
        self.assertTrue(out.endswith(FILES + "\n" + LINE + "\n}\n"))

    def test_refuses_what_it_cannot_edit(self):
        with self.assertRaises(ValueError):
            f.add_line("fixed_clients = {\n  pve = {\n    network = \"default\"\n  }\n}\n", "pve", LINE)
        with self.assertRaises(ValueError):
            f.add_line("fixed_clients = { files = { host = 1 } }\n", "pve", LINE)
        with self.assertRaises(ValueError):
            f.add_line("fixed_clients = {\n" + FILES + "\n", "pve", LINE)

    def test_entry_and_find(self):
        self.assertEqual(f.entry("pve", "default", 211, "AA:BB:CC:00:00:01"), LINE)
        clients = [{"hostname": "pve"}, {"name": "pve-vm"}, {"name": "tv"}]
        self.assertEqual(len(f.find(clients, r"^pve(\.|$)")), 1)


if __name__ == "__main__":
    unittest.main()
