"""Offline tests for the site-name part of scripts/check_public_safe.py."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import check_public_safe as c  # noqa: E402


class SiteNames(unittest.TestCase):
    def test_collects_specific_names_only(self):
        with tempfile.NamedTemporaryFile("w", suffix=".tfvars", delete=False) as f:
            f.write('haos = { zone = "iot" }\nfixed_clients = {\n'
                    '  bigbox = { network = "default", host = 5, mac = "aa:bb:cc:00:00:01", label = "Gizmo Server" }\n'
                    '  files = { network = "homelab", host = 20, mac = "aa:bb:cc:00:00:02" }\n'
                    '  pve = { network = "default", host = 6, mac = "aa:bb:cc:00:00:03" }\n}\n')
        try:
            names = c.site_names(f.name, {"TF_VAR_ssid_base": "MyNetName"})
        finally:
            os.remove(f.name)
        self.assertEqual(names, {"bigbox", "Gizmo", "MyNetName"})

    def test_no_site_file(self):
        self.assertEqual(c.site_names("/nonexistent", {}), set())


if __name__ == "__main__":
    unittest.main()
