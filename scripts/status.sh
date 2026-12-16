#!/usr/bin/env bash
set -euo pipefail

SERVICE_NAME="evolution-cvut-oauth2-proxy.service"
CONFIG_FILE="$HOME/.config/evolution-cvut-thunderbird-oauth2/emailproxy.config"

echo "=== Systemd služba ($SERVICE_NAME) ==="
systemctl --user status "$SERVICE_NAME" --no-pager -n 10 || true

echo
echo "=== Naslouchající porty (127.0.0.1) ==="
if command -v ss >/dev/null 2>&1; then
  ss -tln | grep -E '127\.0\.0\.1:(1993|1587|18080)' || echo "Žádný z výchozích portů (1993/1587/18080) nenaslouchá."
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
python3 - <<'PY'
import socket, time

for host, port in [("outlook.office365.com", 993), ("smtp.office365.com", 587)]:
    t0 = time.monotonic()
    try:
        socket.getaddrinfo(host, port, socket.AF_UNSPEC, socket.SOCK_STREAM)
        print(f"DNS {host}: OK ({time.monotonic() - t0:.2f}s)")
    except OSError as exc:
        print(f"DNS {host}: CHYBA ({exc})")

for port, label in [(1993, "IMAP"), (1587, "SMTP")]:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
            banner = s.recv(1024).decode(errors="replace").strip()
            print(f"{label} 127.0.0.1:{port} -> {banner}")
    except OSError as exc:
        print(f"{label} 127.0.0.1:{port} -> NEDOSTUPNÉ ({exc})")
PY
