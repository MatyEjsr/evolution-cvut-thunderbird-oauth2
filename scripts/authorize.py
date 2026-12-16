#!/usr/bin/env python3
"""Trigger first-time OAuth2 authorization via local IMAP proxy and open the browser automatically."""

from __future__ import annotations

import argparse
import base64
import os
import re
import select
import shutil
import socket
import subprocess
import sys
import threading
import time

URL_PATTERN = re.compile(r"Please visit the following URL to authenticate account \S+:\s+(https://\S+)")
PASSWORD_ENV_VAR = "EVOLUTION_OAUTH2_LOCAL_PASSWORD"


def open_browser(url: str) -> bool:
    """Open URL in desktop browser if a graphical session and xdg-open are available."""
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return False
    xdg_open = shutil.which("xdg-open")
    if not xdg_open:
        return False
    try:
        subprocess.Popen(
            [xdg_open, url],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True
    except OSError:
        return False


def wait_for_port(host: str, port: int, timeout: float = 10.0) -> bool:
    """Wait until a local TCP port accepts connections (mitigates service startup race)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=1.0):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def trigger_imap_login(email: str, password: str, host: str, port: int, timeout: float = 180.0) -> tuple[bool, str]:
    """Connect to the local IMAP proxy and send AUTHENTICATE PLAIN to start OAuth2."""
    auth_bytes = f"\x00{email}\x00{password}".encode("utf-8")
    encoded = base64.b64encode(auth_bytes).decode("ascii")
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            banner = sock.recv(4096).decode("utf-8", errors="replace").strip()
            if not banner.startswith("* OK"):
                return False, f"Unexpected IMAP banner: {banner}"
            sock.sendall(f"A1 AUTHENTICATE PLAIN {encoded}\r\n".encode("utf-8"))
            response_chunks: list[str] = []
            while True:
                data = sock.recv(4096)
                if not data:
                    break
                text = data.decode("utf-8", errors="replace")
                response_chunks.append(text)
                if "A1 OK" in text:
                    sock.sendall(b"A2 LOGOUT\r\n")
                    return True, "IMAP OAuth2 authentication succeeded."
                if "A1 NO" in text or "A1 BAD" in text:
                    return False, text.strip()
            return False, "".join(response_chunks).strip() or "Connection closed before authentication completed."
    except OSError as exc:
        return False, f"Socket error connecting to {host}:{port}: {exc}"


def run_authorization(
    email: str,
    password: str,
    service: str = "evolution-cvut-oauth2-proxy.service",
    host: str = "127.0.0.1",
    port: int = 1993,
    timeout: float = 180.0,
) -> int:
    """Watch journalctl for the OAuth2 login URL while triggering IMAP login."""
    journalctl_bin = shutil.which("journalctl")
    if not journalctl_bin:
        print("journalctl not found; cannot watch proxy logs automatically.", file=sys.stderr)
        return 1

    if not wait_for_port(host, port, timeout=10.0):
        print(f"Proxy port {host}:{port} did not become ready in time.", file=sys.stderr)
        return 1

    proc = subprocess.Popen(
        [journalctl_bin, "--user", "-u", service, "-f", "-n", "0", "--no-pager"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )

    imap_result: dict[str, object] = {}

    def _worker() -> None:
        ok, msg = trigger_imap_login(email, password, host, port, timeout=timeout)
        imap_result["ok"] = ok
        imap_result["msg"] = msg

    # Give journalctl a moment to attach before sending the IMAP command.
    time.sleep(0.5)
    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()

    url_printed = False
    auth_completed_in_log = False
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            remaining = deadline - time.monotonic()
            if proc.stdout is None:
                break
            if not thread.is_alive() and not url_printed:
                break
            if not thread.is_alive() and imap_result.get("ok"):
                break
            if auth_completed_in_log and not thread.is_alive():
                break

            ready, _, _ = select.select([proc.stdout], [], [], min(0.25, max(0.01, remaining)))
            if not ready:
                continue

            line = proc.stdout.readline()
            if not line:
                if proc.poll() is not None:
                    break
                continue

            match = URL_PATTERN.search(line)
            if match and not url_printed:
                url_printed = True
                auth_url = match.group(1)
                print("\n=== Přihlášení přes Microsoft Entra ID (Mozilla Thunderbird App ID) ===")
                print(f"Otevírám URL v prohlížeči:\n{auth_url}\n")
                if not open_browser(auth_url):
                    print("Nepodařilo se automaticky otevřít prohlížeč — zkopírujte prosím výše uvedené URL ručně.")
                print("Dokončete přihlášení účtem ČVUT + MFA v prohlížeči...\n")
            elif "Successfully authenticated IMAP connection" in line or "successfully authenticated" in line.lower():
                auth_completed_in_log = True
                if not thread.is_alive():
                    break
            elif "Caught network error" in line or "Authorisation result error" in line:
                print(f"[proxy] {line.strip()}", file=sys.stderr)
        thread.join(timeout=2.0)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()

    if imap_result.get("ok"):
        print("OK: OAuth2 autorizace proběhla úspěšně a token je uložený.")
        return 0

    # If the upstream IMAP server closed the idle pre-auth socket mid-MFA,
    # run one quick verification login now that the token is stored.
    if auth_completed_in_log:
        ok, msg = trigger_imap_login(email, password, host, port, timeout=15.0)
        if ok:
            print("OK: OAuth2 autorizace proběhla úspěšně a token je uložený.")
            return 0
        print(f"Ověření po autorizaci selhalo: {msg}", file=sys.stderr)
        return 1

    print(f"Autorizace se nedokončila: {imap_result.get('msg', 'timeout')}", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Automate first-time OAuth2 login through email-oauth2-proxy.")
    parser.add_argument("--email", required=True, help="Email address")
    parser.add_argument("--password", default="", help=f"Local dummy password (or set {PASSWORD_ENV_VAR})")
    parser.add_argument("--service", default="evolution-cvut-oauth2-proxy.service", help="systemd user unit name")
    parser.add_argument("--host", default="127.0.0.1", help="Local IMAP proxy host")
    parser.add_argument("--port", type=int, default=1993, help="Local IMAP proxy port")
    parser.add_argument("--timeout", type=float, default=180.0, help="Seconds to wait for MFA completion")
    args = parser.parse_args(argv)

    password = args.password or os.environ.get(PASSWORD_ENV_VAR, "")
    if not password:
        print(f"--password or {PASSWORD_ENV_VAR} is required.", file=sys.stderr)
        return 2

    return run_authorization(
        email=args.email,
        password=password,
        service=args.service,
        host=args.host,
        port=args.port,
        timeout=args.timeout,
    )


if __name__ == "__main__":
    sys.exit(main())
