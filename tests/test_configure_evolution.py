#!/usr/bin/env python3
"""Unit tests for configure_evolution.py."""

from __future__ import annotations

import configparser
import json
import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import authorize  # noqa: E402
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

    def test_keyring_store_and_clear_with_mocked_backend(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            secret_pw = "test-local-secret-xyz"
            with mock.patch.object(ce.keyring, "store_evolution_password", return_value=True) as mock_store, \
                 mock.patch.object(ce.keyring, "clear_evolution_password", return_value=True) as mock_clear:
                result = ce.install_configuration(
                    email="uzivatel@cvut.cz",
                    display_name="Jan Novák",
                    home=home,
                    local_password=secret_pw,
                )
                self.assertTrue(result["keyring_stored"])
                uids = result["manifest"]["source_uids"]
                expected_calls = [
                    mock.call(uids["imap"], secret_pw, 'Evolution Data Source "uzivatel@cvut.cz"'),
                    mock.call(uids["smtp"], secret_pw, 'Evolution Data Source "uzivatel@cvut.cz"'),
                ]
                self.assertEqual(mock_store.call_args_list, expected_calls)

                # Local password must never be persisted in plain config/manifest/source files.
                paths = ce.default_paths(home)
                for p in [paths["proxy_config"], paths["manifest"], *(Path(s) for s in result["manifest"]["source_files"])]:
                    self.assertNotIn(secret_pw, p.read_text(encoding="utf-8"))

                ce.uninstall_configuration(home=home)
                self.assertEqual(
                    mock_clear.call_args_list,
                    [mock.call(uids["imap"]), mock.call(uids["smtp"])],
                )

    def test_merge_preserves_other_accounts_and_clears_tokens_on_rotation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            proxy_path = ce.default_paths(home)["proxy_config"]
            proxy_path.parent.mkdir(parents=True, exist_ok=True)
            proxy_path.write_text(
                "[emailproxy]\n"
                "delete_account_token_on_password_error = False\n\n"
                "[other@example.com]\n"
                "client_id = other-client\n"
                "access_token = other-access\n"
                "refresh_token = other-refresh\n",
                encoding="utf-8",
            )

            ce.install_configuration(email="uzivatel@cvut.cz", display_name="Jan Novák", home=home)
            cfg = configparser.RawConfigParser()
            cfg.optionxform = str
            cfg.read(proxy_path, encoding="utf-8")
            self.assertTrue(cfg.has_section("other@example.com"))
            self.assertEqual(cfg.get("other@example.com", "access_token"), "other-access")
            self.assertTrue(cfg.has_section("uzivatel@cvut.cz"))

            cfg.set("uzivatel@cvut.cz", "access_token", "cvut-old-access")
            cfg.set("uzivatel@cvut.cz", "refresh_token", "cvut-old-refresh")
            with proxy_path.open("w", encoding="utf-8") as handle:
                cfg.write(handle)

            ce.install_configuration(
                email="uzivatel@cvut.cz",
                display_name="Jan Novák",
                home=home,
                clear_tokens=True,
            )
            cfg_after = configparser.RawConfigParser()
            cfg_after.optionxform = str
            cfg_after.read(proxy_path, encoding="utf-8")
            self.assertFalse(cfg_after.has_option("uzivatel@cvut.cz", "access_token"))
            self.assertFalse(cfg_after.has_option("uzivatel@cvut.cz", "refresh_token"))
            self.assertEqual(cfg_after.get("other@example.com", "access_token"), "other-access")
            self.assertEqual(cfg_after.get("other@example.com", "refresh_token"), "other-refresh")

    def test_validation_rejects_bad_email_and_ports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            for bad_email in ("bad [email]@cvut.cz", "user with@space.cz", "no-at-sign"):
                with self.assertRaises(ValueError):
                    ce.install_configuration(email=bad_email, display_name="X", home=home, dry_run=True)
            with self.assertRaises(ValueError):
                ce.install_configuration(
                    email="uzivatel@cvut.cz",
                    display_name="X",
                    home=home,
                    imap_port=1993,
                    smtp_port=1993,
                    dry_run=True,
                )
            for bad_port in (80, 70000):
                with self.assertRaises(ValueError):
                    ce.install_configuration(
                        email="uzivatel@cvut.cz",
                        display_name="X",
                        home=home,
                        imap_port=bad_port,
                        dry_run=True,
                    )

    def test_write_secure_file_does_not_chmod_preexisting_shared_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            shared_dir = Path(tmp) / "shared"
            shared_dir.mkdir(mode=0o755)
            os.chmod(shared_dir, 0o755)
            target = shared_dir / "unit.service"
            ce.write_secure_file(target, "hello\n", file_mode=0o644, dir_mode=0o700, force_dir_mode=False)
            self.assertEqual(stat.S_IMODE(shared_dir.stat().st_mode), 0o755)
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o644)

    def test_authorize_select_loop_exits_promptly_without_deadlock(self) -> None:
        r_fd, w_fd = os.pipe()
        r_stream = os.fdopen(r_fd, "r", encoding="utf-8", buffering=1)

        class FakeProc:
            def __init__(self) -> None:
                self.stdout = r_stream

            def poll(self):
                return None

            def terminate(self) -> None:
                pass

            def wait(self, timeout=None) -> int:
                return 0

            def kill(self) -> None:
                pass

        try:
            with mock.patch.object(authorize.shutil, "which", return_value="/usr/bin/journalctl"), \
                 mock.patch.object(authorize, "wait_for_port", return_value=True), \
                 mock.patch.object(authorize.subprocess, "Popen", return_value=FakeProc()), \
                 mock.patch.object(authorize, "trigger_imap_login", return_value=(False, "Connection refused")):
                t0 = time.monotonic()
                rc = authorize.run_authorization("uzivatel@cvut.cz", "oauth2", timeout=5.0)
                elapsed = time.monotonic() - t0
                self.assertEqual(rc, 1)
                self.assertLess(elapsed, 2.0)
        finally:
            os.close(w_fd)
            r_stream.close()


if __name__ == "__main__":
    unittest.main()
