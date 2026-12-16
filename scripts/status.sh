#!/usr/bin/env bash
set -euo pipefail

SERVICE_NAME="evolution-cvut-oauth2-proxy.service"
CONFIG_FILE="$HOME/.config/evolution-cvut-thunderbird-oauth2/emailproxy.config"

read -r IMAP_PORT SMTP_PORT REDIRECT_PORT < <(
  python3 - "$CONFIG_FILE" <<'PY'
import configparser, pathlib, sys, urllib.parse

imap_port, smtp_port, redirect_port = 1993, 1587, 18080
cfg_path = pathlib.Path(sys.argv[1])
if cfg_path.exists():
    cfg = configparser.RawConfigParser()
    cfg.read(cfg_path, encoding="utf-8")
    for sec in cfg.sections():
        if sec.startswith("IMAP-") and sec[5:].isdigit():
            imap_port = int(sec[5:])
        elif sec.startswith("SMTP-") and sec[5:].isdigit():
            smtp_port = int(sec[5:])
        elif "@" in sec and cfg.has_option(sec, "redirect_uri"):
            parsed = urllib.parse.urlparse(cfg.get(sec, "redirect_uri"))
            if parsed.port:
                redirect_port = parsed.port
print(imap_port, smtp_port, redirect_port)
PY
)

echo "=== Systemd služba ($SERVICE_NAME) ==="
systemctl --user status "$SERVICE_NAME" --no-pager -n 10 || true

echo
echo "=== Naslouchající porty (127.0.0.1) ==="
if command -v ss >/dev/null 2>&1; then
  ss -tln | grep -E "127\.0\.0\.1:(${IMAP_PORT}|${SMTP_PORT}|${REDIRECT_PORT})\b" || echo "Žádný z nakonfigurovaných portů ($IMAP_PORT/$SMTP_PORT/$REDIRECT_PORT) nenaslouchá."
fi

echo
echo "=== Konfigurace a oprávnění ==="
if [[ -f "$CONFIG_FILE" ]]; then
  ls -la "$CONFIG_FILE"
else
  echo "Nenalezeno: $CONFIG_FILE"
fi

echo
echo "=== Test DNS a lokálních IMAP/SMTP bannerů ==="
python3 - "$IMAP_PORT" "$SMTP_PORT" <<'PY'
import socket, sys, time

imap_port = int(sys.argv[1])
smtp_port = int(sys.argv[2])

for host, port in [("outlook.office365.com", 993), ("smtp.office365.com", 587)]:
    t0 = time.monotonic()
    try:
        socket.getaddrinfo(host, port, socket.AF_UNSPEC, socket.SOCK_STREAM)
        print(f"DNS {host}: OK ({time.monotonic() - t0:.2f}s)")
    except OSError as exc:
        print(f"DNS {host}: CHYBA ({exc})")

for port, label in [(imap_port, "IMAP"), (smtp_port, "SMTP")]:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
            banner = s.recv(1024).decode(errors="replace").strip()
            print(f"{label} 127.0.0.1:{port} -> {banner}")
    except OSError as exc:
        print(f"{label} 127.0.0.1:{port} -> NEDOSTUPNÉ ({exc})")
PY
