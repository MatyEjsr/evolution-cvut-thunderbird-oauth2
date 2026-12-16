#!/usr/bin/env python3
"""Configure email-oauth2-proxy, systemd user unit, and Evolution .source files."""

from __future__ import annotations

import argparse
import configparser
import json
import os
import secrets
import sys
from io import StringIO
from pathlib import Path
from typing import Any

try:
    import keyring
except ImportError:  # pragma: no cover
    from scripts import keyring  # type: ignore

THUNDERBIRD_CLIENT_ID = "9e5f94bc-e8a4-4e73-b8be-63364c29d753"
DEFAULT_TENANT = "common"
DEFAULT_IMAP_PORT = 1993
DEFAULT_SMTP_PORT = 1587
DEFAULT_REDIRECT_PORT = 18080
SERVICE_NAME = "evolution-cvut-oauth2-proxy.service"
APP_DIR_NAME = "evolution-cvut-thunderbird-oauth2"
OAUTH2_SCOPES = (
    "https://outlook.office.com/IMAP.AccessAsUser.All "
    "https://outlook.office.com/SMTP.Send offline_access"
)
TOKEN_KEYS = ("access_token", "access_token_expiry", "refresh_token", "last_activity")


def validate_inputs(email: str, imap_port: int, smtp_port: int, redirect_port: int) -> None:
    """Validate email and port arguments to prevent INI injection and port collisions."""
    if not email or "@" not in email:
        raise ValueError("Email must be a non-empty address containing '@'.")
    if any(ch.isspace() or ch in "[]" for ch in email):
        raise ValueError("Email must not contain whitespace or '[' / ']' characters.")

    for name, port in (("imap_port", imap_port), ("smtp_port", smtp_port), ("redirect_port", redirect_port)):
        if not isinstance(port, int) or isinstance(port, bool) or not (1024 <= port <= 65535):
            raise ValueError(f"{name} must be an integer between 1024 and 65535 (got {port!r}).")

    if len({imap_port, smtp_port, redirect_port}) != 3:
        raise ValueError("imap_port, smtp_port, and redirect_port must all be distinct.")


def detect_evolution_sources_dir(home: Path, override: str | None = None) -> Path:
    """Return the Evolution sources directory (native or Flatpak fallback)."""
    if override:
        return Path(override).expanduser()
    native = home / ".config" / "evolution" / "sources"
    flatpak = home / ".var" / "app" / "org.gnome.Evolution" / "config" / "evolution" / "sources"
    if native.exists():
        return native
    if flatpak.exists():
        return flatpak
    return native


def default_paths(home: Path, evolution_sources_override: str | None = None) -> dict[str, Path]:
    """Compute user-space paths for config, systemd unit, venv, manifest, and Evolution sources."""
    config_dir = home / ".config" / APP_DIR_NAME
    data_dir = home / ".local" / "share" / APP_DIR_NAME
    systemd_dir = home / ".config" / "systemd" / "user"
    return {
        "config_dir": config_dir,
        "proxy_config": config_dir / "emailproxy.config",
        "manifest": config_dir / "manifest.json",
        "data_dir": data_dir,
        "venv_dir": data_dir / "venv",
        "systemd_dir": systemd_dir,
        "unit_file": systemd_dir / SERVICE_NAME,
        "evolution_sources": detect_evolution_sources_dir(home, evolution_sources_override),
    }


def write_secure_file(
    path: Path,
    content: str,
    file_mode: int = 0o600,
    dir_mode: int | None = None,
    force_dir_mode: bool = False,
) -> None:
    """Write a text file securely without altering permissions on pre-existing shared directories."""
    existed_before = path.parent.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    if dir_mode is not None and (force_dir_mode or not existed_before):
        os.chmod(path.parent, dir_mode)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, file_mode)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(content)
    os.chmod(path, file_mode)


def render_emailproxy_config(
    email: str,
    client_id: str = THUNDERBIRD_CLIENT_ID,
    tenant: str = DEFAULT_TENANT,
    imap_port: int = DEFAULT_IMAP_PORT,
    smtp_port: int = DEFAULT_SMTP_PORT,
    redirect_port: int = DEFAULT_REDIRECT_PORT,
) -> str:
    """Render emailproxy.config INI content for Outlook/Microsoft 365 IMAP+SMTP OAuth2."""
    return (
        "[emailproxy]\n"
        "delete_account_token_on_password_error = False\n\n"
        f"[IMAP-{imap_port}]\n"
        "server_address = outlook.office365.com\n"
        "server_port = 993\n"
        "local_address = 127.0.0.1\n\n"
        f"[SMTP-{smtp_port}]\n"
        "server_address = smtp.office365.com\n"
        "server_port = 587\n"
        "server_starttls = True\n"
        "local_address = 127.0.0.1\n\n"
        f"[{email}]\n"
        f"permission_url = https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize\n"
        f"token_url = https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token\n"
        f"oauth2_scope = {OAUTH2_SCOPES}\n"
        f"redirect_uri = http://localhost:{redirect_port}\n"
        f"client_id = {client_id}\n"
        "client_secret =\n"
    )


def merge_emailproxy_config(
    existing_text: str | None,
    new_text: str,
    email: str,
    clear_tokens: bool = False,
) -> str:
    """Merge new account/listener sections into existing emailproxy.config without clobbering other accounts."""
    if not existing_text:
        return new_text

    merged_cfg = configparser.RawConfigParser()
    merged_cfg.optionxform = str
    merged_cfg.read_string(existing_text)

    new_cfg = configparser.RawConfigParser()
    new_cfg.optionxform = str
    new_cfg.read_string(new_text)

    preserved_tokens: dict[str, str] = {}
    if not clear_tokens and merged_cfg.has_section(email):
        for key in TOKEN_KEYS:
            if merged_cfg.has_option(email, key):
                preserved_tokens[key] = merged_cfg.get(email, key)

    for section in new_cfg.sections():
        if section == email:
            # Replace configured account fields cleanly, then restore any cached OAuth2 tokens.
            merged_cfg.remove_section(section)
            merged_cfg.add_section(section)
        elif not merged_cfg.has_section(section):
            merged_cfg.add_section(section)

        for key, value in new_cfg.items(section):
            merged_cfg.set(section, key, value)

    for key, value in preserved_tokens.items():
        merged_cfg.set(email, key, value)

    buf = StringIO()
    merged_cfg.write(buf)
    return buf.getvalue()


def render_systemd_unit(venv_bin_emailproxy: Path, proxy_config: Path) -> str:
    """Render systemd --user unit content for the OAuth2 proxy."""
    return (
        "[Unit]\n"
        "Description=Email OAuth 2.0 Proxy (Thunderbird App ID for Evolution / Microsoft 365)\n"
        "After=network-online.target\n"
        "Wants=network-online.target\n\n"
        "[Service]\n"
        "Type=simple\n"
        f"ExecStart={venv_bin_emailproxy} --no-gui --local-server-auth --config-file {proxy_config}\n"
        "Restart=on-failure\n"
        "RestartSec=5\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def render_evolution_sources(
    email: str,
    display_name: str,
    imap_port: int = DEFAULT_IMAP_PORT,
    smtp_port: int = DEFAULT_SMTP_PORT,
    imap_uid: str | None = None,
    smtp_uid: str | None = None,
    identity_uid: str | None = None,
) -> dict[str, str]:
    """Render the 3 Evolution .source files (IMAP account, SMTP transport, Mail Identity)."""
    imap_uid = imap_uid or secrets.token_hex(20)
    smtp_uid = smtp_uid or secrets.token_hex(20)
    identity_uid = identity_uid or secrets.token_hex(20)

    imap_source = (
        "[Data Source]\n"
        f"DisplayName={email}\n"
        "Enabled=true\n"
        "Parent=\n\n"
        "[Mail Account]\n"
        "BackendName=imapx\n"
        f"IdentityUid={identity_uid}\n"
        "ArchiveFolder=\n"
        "NeedsInitialSetup=false\n"
        "MarkSeen=inconsistent\n"
        "MarkSeenTimeout=1500\n"
        "Builtin=false\n\n"
        "[Authentication]\n"
        "Host=127.0.0.1\n"
        "Method=PLAIN\n"
        f"Port={imap_port}\n"
        "ProxyUid=system-proxy\n"
        "RememberPassword=true\n"
        f"User={email}\n"
        "CredentialName=\n"
        "IsExternal=false\n\n"
        "[Security]\n"
        "Method=none\n\n"
        "[Offline]\n"
        "StaySynchronized=true\n\n"
        "[Imapx Backend]\n"
        "FilterInbox=true\n"
        "StoreChangesInterval=3\n"
        "LimitByAge=false\n"
        "LimitUnit=years\n"
        "LimitValue=1\n"
        "UseMultiFetch=false\n"
        "CheckAll=false\n"
        "CheckSubscribed=false\n"
        "ConcurrentConnections=3\n"
        "FetchOrder=ascending\n"
        "FilterAll=false\n"
        "FilterJunk=false\n"
        "FilterJunkInbox=false\n"
        "Namespace=\n"
        "RealJunkPath=\n"
        "RealTrashPath=\n"
        "ShellCommand=ssh -C -l %u %h exec /usr/sbin/imapd\n"
        "UseIdle=true\n"
        "UseNamespace=false\n"
        "UseQresync=false\n"
        "UseRealJunkPath=false\n"
        "UseRealTrashPath=false\n"
        "UseShellCommand=false\n"
        "UseSubscriptions=false\n"
        "IgnoreOtherUsersNamespace=false\n"
        "IgnoreSharedFoldersNamespace=false\n"
        "FullUpdateOnMeteredNetwork=true\n"
        "SendClientId=false\n"
        "SingleClientMode=false\n\n"
        "[Refresh]\n"
        "Enabled=true\n"
        "EnabledOnMeteredNetwork=true\n"
        "IntervalMinutes=15\n"
    )

    smtp_source = (
        "[Data Source]\n"
        f"DisplayName={email}\n"
        "Enabled=true\n"
        "Parent=\n\n"
        "[Authentication]\n"
        "Host=127.0.0.1\n"
        "Method=PLAIN\n"
        f"Port={smtp_port}\n"
        "ProxyUid=system-proxy\n"
        "RememberPassword=true\n"
        f"User={email}\n"
        "CredentialName=\n"
        "IsExternal=false\n\n"
        "[Security]\n"
        "Method=none\n\n"
        "[Mail Transport]\n"
        "BackendName=smtp\n\n"
        "[Smtp Backend]\n"
        "ReencodeData=false\n"
        "DsnRetFull=false\n"
        "DsnNotifySuccess=false\n"
        "DsnNotifyFailure=true\n"
        "DsnNotifyDelay=false\n"
    )

    identity_source = (
        "[Data Source]\n"
        f"DisplayName={email}\n"
        "Enabled=true\n"
        "Parent=\n\n"
        "[Mail Submission]\n"
        "SentFolder=\n"
        f"TransportUid={smtp_uid}\n"
        "RepliesToOriginFolder=false\n"
        "UseSentFolder=true\n\n"
        "[Mail Composition]\n"
        "Bcc=\n"
        "Cc=\n"
        "DraftsFolder=\n"
        "ReplyStyle=default\n"
        "SignImip=true\n"
        "TemplatesFolder=\n"
        "StartBottom=inconsistent\n"
        "TopSignature=inconsistent\n"
        "Language=\n\n"
        "[Mail Identity]\n"
        f"Address={email}\n"
        "Aliases=\n"
        f"Name={display_name}\n"
        "Organization=\n"
        "ReplyTo=\n"
        "SignatureUid=none\n"
    )

    return {
        f"{imap_uid}.source": imap_source,
        f"{smtp_uid}.source": smtp_source,
        f"{identity_uid}.source": identity_source,
    }


def load_manifest(manifest_path: Path) -> dict[str, Any] | None:
    """Load existing installation manifest if present."""
    if not manifest_path.exists():
        return None
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def install_configuration(
    email: str,
    display_name: str,
    home: Path | None = None,
    client_id: str = THUNDERBIRD_CLIENT_ID,
    tenant: str = DEFAULT_TENANT,
    imap_port: int = DEFAULT_IMAP_PORT,
    smtp_port: int = DEFAULT_SMTP_PORT,
    redirect_port: int = DEFAULT_REDIRECT_PORT,
    evolution_sources_override: str | None = None,
    local_password: str | None = None,
    clear_tokens: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Generate and optionally write all proxy, systemd, and Evolution files."""
    validate_inputs(email, imap_port, smtp_port, redirect_port)

    resolved_home = (home or Path.home()).expanduser()
    paths = default_paths(resolved_home, evolution_sources_override)
    existing_manifest = load_manifest(paths["manifest"])

    # Reuse UIDs on re-run so Evolution accounts are updated idempotently instead of duplicated.
    imap_uid = smtp_uid = identity_uid = None
    if existing_manifest and isinstance(existing_manifest.get("source_uids"), dict):
        uids = existing_manifest["source_uids"]
        imap_uid = uids.get("imap")
        smtp_uid = uids.get("smtp")
        identity_uid = uids.get("identity")

    imap_uid = imap_uid or secrets.token_hex(20)
    smtp_uid = smtp_uid or secrets.token_hex(20)
    identity_uid = identity_uid or secrets.token_hex(20)

    raw_proxy_cfg = render_emailproxy_config(
        email=email,
        client_id=client_id,
        tenant=tenant,
        imap_port=imap_port,
        smtp_port=smtp_port,
        redirect_port=redirect_port,
    )
    existing_proxy_text = (
        paths["proxy_config"].read_text(encoding="utf-8") if paths["proxy_config"].exists() else None
    )
    proxy_cfg = merge_emailproxy_config(
        existing_proxy_text,
        raw_proxy_cfg,
        email,
        clear_tokens=clear_tokens,
    )
    unit_text = render_systemd_unit(paths["venv_dir"] / "bin" / "emailproxy", paths["proxy_config"])
    sources = render_evolution_sources(
        email=email,
        display_name=display_name,
        imap_port=imap_port,
        smtp_port=smtp_port,
        imap_uid=imap_uid,
        smtp_uid=smtp_uid,
        identity_uid=identity_uid,
    )

    manifest_data: dict[str, Any] = {
        "email": email,
        "service_name": SERVICE_NAME,
        "config_dir": str(paths["config_dir"]),
        "data_dir": str(paths["data_dir"]),
        "unit_file": str(paths["unit_file"]),
        "evolution_sources_dir": str(paths["evolution_sources"]),
        "source_uids": {"imap": imap_uid, "smtp": smtp_uid, "identity": identity_uid},
        "source_files": [str(paths["evolution_sources"] / name) for name in sources],
    }

    if dry_run:
        return {
            "dry_run": True,
            "paths": {k: str(v) for k, v in paths.items()},
            "manifest": manifest_data,
            "proxy_config": proxy_cfg,
            "unit_file": unit_text,
            "sources": sources,
        }

    write_secure_file(
        paths["proxy_config"],
        proxy_cfg,
        file_mode=0o600,
        dir_mode=0o700,
        force_dir_mode=True,
    )
    write_secure_file(
        paths["unit_file"],
        unit_text,
        file_mode=0o644,
        dir_mode=0o755,
        force_dir_mode=False,
    )
    for filename, content in sources.items():
        write_secure_file(
            paths["evolution_sources"] / filename,
            content,
            file_mode=0o600,
            dir_mode=0o700,
            force_dir_mode=False,
        )
    write_secure_file(
        paths["manifest"],
        json.dumps(manifest_data, indent=2, ensure_ascii=False) + "\n",
        file_mode=0o600,
        dir_mode=0o700,
        force_dir_mode=True,
    )

    keyring_stored = False
    if local_password:
        label = f'Evolution Data Source "{email}"'
        imap_ok = keyring.store_evolution_password(imap_uid, local_password, label)
        smtp_ok = keyring.store_evolution_password(smtp_uid, local_password, label)
        keyring_stored = imap_ok and smtp_ok

    return {
        "dry_run": False,
        "manifest": manifest_data,
        "keyring_stored": keyring_stored,
    }


def uninstall_configuration(
    home: Path | None = None,
    evolution_sources_override: str | None = None,
    clear_keyring: bool = True,
    dry_run: bool = False,
) -> list[str]:
    """Remove only files tracked by manifest.json, preserving all other user accounts."""
    import shutil

    resolved_home = (home or Path.home()).expanduser()
    paths = default_paths(resolved_home, evolution_sources_override)
    manifest = load_manifest(paths["manifest"])
    removed: list[str] = []

    if manifest:
        uids = manifest.get("source_uids")
        if clear_keyring and not dry_run and isinstance(uids, dict):
            for key in ("imap", "smtp"):
                uid = uids.get(key)
                if uid:
                    keyring.clear_evolution_password(uid)
        for src in manifest.get("source_files", []):
            src_path = Path(src)
            if src_path.exists():
                if not dry_run:
                    src_path.unlink()
                removed.append(str(src_path))
        unit_path = Path(manifest.get("unit_file", paths["unit_file"]))
        if unit_path.exists():
            if not dry_run:
                unit_path.unlink()
            removed.append(str(unit_path))
    elif paths["unit_file"].exists():
        if not dry_run:
            paths["unit_file"].unlink()
        removed.append(str(paths["unit_file"]))

    for directory in (paths["config_dir"], paths["data_dir"]):
        if directory.exists():
            if not dry_run:
                shutil.rmtree(directory)
            removed.append(str(directory))

    return removed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Configure Evolution OAuth2 proxy with Thunderbird App ID.")
    parser.add_argument("--email", help="Email address (e.g. uzivatel@cvut.cz)")
    parser.add_argument("--name", default="", help="Display name for Mail Identity")
    parser.add_argument("--client-id", default=THUNDERBIRD_CLIENT_ID, help="Entra ID Application (Client) ID")
    parser.add_argument("--tenant", default=DEFAULT_TENANT, help="Microsoft Entra ID tenant (default: common)")
    parser.add_argument("--imap-port", type=int, default=DEFAULT_IMAP_PORT, help="Local IMAP proxy port")
    parser.add_argument("--smtp-port", type=int, default=DEFAULT_SMTP_PORT, help="Local SMTP proxy port")
    parser.add_argument("--redirect-port", type=int, default=DEFAULT_REDIRECT_PORT, help="Local OAuth redirect port")
    parser.add_argument("--home", help="Override home directory (mainly for testing)")
    parser.add_argument("--evolution-sources-dir", help="Override Evolution .source directory")
    parser.add_argument(
        "--store-keyring-password",
        default=None,
        help="Store local proxy password in GNOME Keyring for IMAP and SMTP UIDs",
    )
    parser.add_argument(
        "--store-keyring-from-env",
        action="store_true",
        help=f"Read local proxy password from {keyring.PASSWORD_ENV_VAR} and store in GNOME Keyring",
    )
    parser.add_argument(
        "--clear-tokens",
        action="store_true",
        help="Drop cached OAuth2 tokens for --email (use when rotating local proxy password)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print planned changes without writing files")
    parser.add_argument("--uninstall", action="store_true", help="Remove files created by this installer")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    home = Path(args.home) if args.home else None

    if args.uninstall:
        removed = uninstall_configuration(
            home=home,
            evolution_sources_override=args.evolution_sources_dir,
            dry_run=args.dry_run,
        )
        prefix = "[dry-run] Would remove" if args.dry_run else "Removed"
        if removed:
            for item in removed:
                print(f"{prefix}: {item}")
        else:
            print("Nothing to uninstall.")
        return 0

    if not args.email or "@" not in args.email:
        parser.error("--email with a valid address is required unless --uninstall is specified.")

    local_password = args.store_keyring_password
    if args.store_keyring_from_env:
        local_password = os.environ.get(keyring.PASSWORD_ENV_VAR) or local_password

    try:
        result = install_configuration(
            email=args.email.strip(),
            display_name=args.name.strip(),
            home=home,
            client_id=args.client_id.strip(),
            tenant=args.tenant.strip(),
            imap_port=args.imap_port,
            smtp_port=args.smtp_port,
            redirect_port=args.redirect_port,
            evolution_sources_override=args.evolution_sources_dir,
            local_password=local_password,
            clear_tokens=args.clear_tokens,
            dry_run=args.dry_run,
        )
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    if args.dry_run:
        print("[dry-run] Would write:")
        print(f"  - {result['paths']['proxy_config']}")
        print(f"  - {result['paths']['unit_file']}")
        for src_name in result["sources"]:
            print(f"  - {Path(result['paths']['evolution_sources']) / src_name}")
        print(f"  - {result['paths']['manifest']}")
    else:
        print("Configured files:")
        for src_path in result["manifest"]["source_files"]:
            print(f"  - {src_path}")
        print(f"  - {result['manifest']['unit_file']}")
        print(f"  - {Path(result['manifest']['config_dir']) / 'emailproxy.config'}")
        if result.get("keyring_stored"):
            print("Keyring: stored local IMAP/SMTP password in GNOME Keyring.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
