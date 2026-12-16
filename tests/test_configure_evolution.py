#!/usr/bin/env python3
"""Unit tests for configure_evolution.py."""

from __future__ import annotations

import configparser
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import configure_evolution as ce  # noqa: E402


class TestConfigureEvolution(unittest.TestCase):
    def test_install_creates_valid_configs_and_permissions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            result = ce.install_configuration(
                email="uzivatel@cvut.cz",
                display_name="Jan Novák",
                home=home,
            )
            self.assertFalse(result["dry_run"])

            paths = ce.default_paths(home)
            proxy_cfg_path = paths["proxy_config"]
            unit_path = paths["unit_file"]
            manifest_path = paths["manifest"]

            self.assertTrue(proxy_cfg_path.exists())
            self.assertEqual(stat.S_IMODE(proxy_cfg_path.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(paths["config_dir"].stat().st_mode), 0o700)

            cfg = configparser.RawConfigParser()
            cfg.optionxform = str
            cfg.read(proxy_cfg_path, encoding="utf-8")
            self.assertEqual(cfg.get("IMAP-1993", "server_address"), "outlook.office365.com")
            self.assertEqual(cfg.get("IMAP-1993", "local_address"), "127.0.0.1")
            self.assertEqual(cfg.get("SMTP-1587", "server_address"), "smtp.office365.com")
            self.assertEqual(cfg.get("SMTP-1587", "server_starttls"), "True")
            self.assertEqual(cfg.get("uzivatel@cvut.cz", "client_id"), ce.THUNDERBIRD_CLIENT_ID)
            self.assertEqual(cfg.get("uzivatel@cvut.cz", "redirect_uri"), "http://localhost:18080")
            self.assertIn("IMAP.AccessAsUser.All", cfg.get("uzivatel@cvut.cz", "oauth2_scope"))

            unit_text = unit_path.read_text(encoding="utf-8")
            self.assertIn("--no-gui --local-server-auth --config-file", unit_text)

            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            uids = manifest["source_uids"]
            imap_file = paths["evolution_sources"] / f"{uids['imap']}.source"
            smtp_file = paths["evolution_sources"] / f"{uids['smtp']}.source"
            id_file = paths["evolution_sources"] / f"{uids['identity']}.source"

            for src_file in (imap_file, smtp_file, id_file):
                self.assertTrue(src_file.exists())
                self.assertEqual(stat.S_IMODE(src_file.stat().st_mode), 0o600)

            imap_cfg = configparser.RawConfigParser()
            imap_cfg.optionxform = str
            imap_cfg.read(imap_file, encoding="utf-8")
            self.assertEqual(imap_cfg.get("Mail Account", "BackendName"), "imapx")
            self.assertEqual(imap_cfg.get("Mail Account", "IdentityUid"), uids["identity"])
            self.assertEqual(imap_cfg.get("Authentication", "Host"), "127.0.0.1")
            self.assertEqual(imap_cfg.get("Authentication", "Port"), "1993")
            self.assertEqual(imap_cfg.get("Imapx Backend", "SendClientId"), "false")

            id_cfg = configparser.RawConfigParser()
            id_cfg.optionxform = str
            id_cfg.read(id_file, encoding="utf-8")
            self.assertEqual(id_cfg.get("Mail Submission", "TransportUid"), uids["smtp"])
            self.assertEqual(id_cfg.get("Mail Identity", "Address"), "uzivatel@cvut.cz")
            self.assertEqual(id_cfg.get("Mail Identity", "Name"), "Jan Novák")

    def test_dry_run_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            result = ce.install_configuration(
                email="uzivatel@cvut.cz",
                display_name="Jan Novák",
                home=home,
                dry_run=True,
            )
            self.assertTrue(result["dry_run"])
            self.assertEqual(list(home.iterdir()), [])

    def test_uninstall_preserves_unrelated_sources(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            paths = ce.default_paths(home)
            paths["evolution_sources"].mkdir(parents=True, exist_ok=True)
            unrelated = paths["evolution_sources"] / "existing-gmail.source"
            unrelated.write_text("[Data Source]\nDisplayName=other@gmail.com\n", encoding="utf-8")

            result = ce.install_configuration(
                email="uzivatel@cvut.cz",
                display_name="Jan Novák",
                home=home,
            )
            created_sources = [Path(p) for p in result["manifest"]["source_files"]]
            self.assertTrue(all(p.exists() for p in created_sources))

            removed = ce.uninstall_configuration(home=home)
            self.assertTrue(len(removed) >= 5)
            self.assertTrue(unrelated.exists())
            self.assertFalse(any(p.exists() for p in created_sources))
            self.assertFalse(paths["unit_file"].exists())
            self.assertFalse(paths["config_dir"].exists())

    def test_reinstall_preserves_existing_tokens(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            ce.install_configuration(email="uzivatel@cvut.cz", display_name="Jan Novák", home=home)
            proxy_path = ce.default_paths(home)["proxy_config"]
            with proxy_path.open("a", encoding="utf-8") as handle:
                handle.write("access_token = dummy-access\nrefresh_token = dummy-refresh\n")

            ce.install_configuration(email="uzivatel@cvut.cz", display_name="Jan Novák", home=home)
            updated = proxy_path.read_text(encoding="utf-8")
            self.assertIn("access_token = dummy-access", updated)
            self.assertIn("refresh_token = dummy-refresh", updated)


if __name__ == "__main__":
    unittest.main()
