#!/usr/bin/env python3
"""Optional GNOME Keyring helper using gi.repository.Secret (no secret-tool binary required)."""

from __future__ import annotations

import argparse
import os
import sys

EVOLUTION_SCHEMA_NAME = "org.gnome.Evolution.Data.Source"
EDS_ORIGIN = "evolution-data-server"
PASSWORD_ENV_VAR = "EVOLUTION_OAUTH2_LOCAL_PASSWORD"


def _load_secret_module():
    """Return (Secret, schema) or (None, None) if Secret Service is unavailable."""
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        return None, None
    try:
        import gi

        gi.require_version("Secret", "1")
        from gi.repository import Secret

        schema = Secret.Schema.new(
            EVOLUTION_SCHEMA_NAME,
            Secret.SchemaFlags.NONE,
            {
                "e-source-uid": Secret.SchemaAttributeType.STRING,
                "eds-origin": Secret.SchemaAttributeType.STRING,
            },
        )
        return Secret, schema
    except Exception:
        return None, None


def is_keyring_available() -> bool:
    """Return True if D-Bus session and gi.repository.Secret are available."""
    secret_mod, schema = _load_secret_module()
    if secret_mod is None or schema is None:
        return False
    try:
        service = secret_mod.Service.get_sync(secret_mod.ServiceFlags.NONE, None)
        return service is not None
    except Exception:
        return False


def lookup_evolution_password(uid: str) -> str | None:
    """Look up a stored password for an Evolution ESource UID, or return None."""
    secret_mod, schema = _load_secret_module()
    if secret_mod is None or schema is None:
        return None
    try:
        pw = secret_mod.password_lookup_sync(
            schema,
            {"e-source-uid": uid, "eds-origin": EDS_ORIGIN},
            None,
        )
        return str(pw) if pw else None
    except Exception:
        return None


def store_evolution_password(uid: str, password: str, label: str) -> bool:
    """Store a password for an Evolution ESource UID in the default GNOME Keyring."""
    secret_mod, schema = _load_secret_module()
    if secret_mod is None or schema is None:
        return False
    try:
        return bool(
            secret_mod.password_store_sync(
                schema,
                {"e-source-uid": uid, "eds-origin": EDS_ORIGIN},
                secret_mod.COLLECTION_DEFAULT,
                label,
                password,
                None,
            )
        )
    except Exception:
        return False


def clear_evolution_password(uid: str) -> bool:
    """Remove any stored password for an Evolution ESource UID from GNOME Keyring."""
    secret_mod, schema = _load_secret_module()
    if secret_mod is None or schema is None:
        return False
    try:
        return bool(
            secret_mod.password_clear_sync(
                schema,
                {"e-source-uid": uid, "eds-origin": EDS_ORIGIN},
                None,
            )
        )
    except Exception:
        return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manage Evolution ESource passwords in GNOME Keyring.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true", help="Exit 0 if GNOME Keyring is available")
    group.add_argument("--lookup", metavar="UID", help="Print stored password for ESource UID if found")
    group.add_argument("--store", metavar="UID", help="Store password for ESource UID")
    group.add_argument("--clear", metavar="UID", help="Clear password for ESource UID")
    parser.add_argument("--password", default="", help=f"Password to store (or set {PASSWORD_ENV_VAR})")
    parser.add_argument("--label", default="Evolution Data Source", help="Keyring item label (with --store)")
    args = parser.parse_args(argv)

    if args.check:
        return 0 if is_keyring_available() else 1
    if args.lookup:
        pw = lookup_evolution_password(args.lookup)
        if pw is None:
            return 1
        sys.stdout.write(pw)
        return 0
    if args.store:
        pw = args.password or os.environ.get(PASSWORD_ENV_VAR, "")
        if not pw:
            print(f"--password or {PASSWORD_ENV_VAR} is required with --store", file=sys.stderr)
            return 2
        return 0 if store_evolution_password(args.store, pw, args.label) else 1
    if args.clear:
        return 0 if clear_evolution_password(args.clear) else 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
