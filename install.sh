#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR_NAME="evolution-cvut-thunderbird-oauth2"
SERVICE_NAME="evolution-cvut-oauth2-proxy.service"

EMAIL=""
DISPLAY_NAME=""
LOCAL_PASSWORD=""
CLIENT_ID="9e5f94bc-e8a4-4e73-b8be-63364c29d753"
TENANT="common"
IMAP_PORT=1993
SMTP_PORT=1587
REDIRECT_PORT=18080
SKIP_AUTH=0
DRY_RUN=0
EVOLUTION_SOURCES_DIR=""

usage() {
  cat <<'EOF'
Použití: ./install.sh [volby]

Nainstaluje lokální OAuth2 proxy (email-oauth2-proxy) s Client ID Mozilla Thunderbirdu
a nakonfiguruje účet IMAP/SMTP v GNOME Evolution bez použití sudo.

Volby:
  --email EMAIL                E-mailová adresa (např. uzivatel@cvut.cz)
  --name JMÉNO                 Zobrazované jméno odesílatele (např. "Jan Novák")
  --local-password HESLO       Lokální zástupné heslo (NE vaše ČVUT SSO heslo; výchozí: oauth2)
  --client-id UUID             Microsoft Entra ID Client ID (výchozí: 9e5f94bc-e8a4-4e73-b8be-63364c29d753)
  --tenant TENANT              Entra ID tenant (výchozí: common)
  --imap-port PORT             Lokální IMAP port (výchozí: 1993)
  --smtp-port PORT             Lokální SMTP port (výchozí: 1587)
  --redirect-port PORT         Lokální OAuth2 redirect port (výchozí: 18080)
  --evolution-sources-dir DIR  Vlastní cesta ke složce .source souborů Evolutionu
  --skip-auth                  Nespouštět automatickou autorizaci prohlížečem na konci
  --dry-run                    Pouze ukázat plánované soubory bez zápisu na disk
  -h, --help                   Zobrazit tuto nápovědu
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --email) EMAIL="${2:-}"; shift 2 ;;
    --name) DISPLAY_NAME="${2:-}"; shift 2 ;;
    --local-password) LOCAL_PASSWORD="${2:-}"; shift 2 ;;
    --client-id) CLIENT_ID="${2:-}"; shift 2 ;;
    --tenant) TENANT="${2:-}"; shift 2 ;;
    --imap-port) IMAP_PORT="${2:-}"; shift 2 ;;
    --smtp-port) SMTP_PORT="${2:-}"; shift 2 ;;
    --redirect-port) REDIRECT_PORT="${2:-}"; shift 2 ;;
    --evolution-sources-dir) EVOLUTION_SOURCES_DIR="${2:-}"; shift 2 ;;
    --skip-auth) SKIP_AUTH=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Neznámá volba: $1" >&2; usage; exit 2 ;;
  esac
done

if [[ -z "$EMAIL" ]]; then
  read -r -p "Zadejte e-mailovou adresu (např. uzivatel@cvut.cz): " EMAIL
fi
if [[ "$EMAIL" != *"@"* ]]; then
  echo "Chyba: zadejte platnou e-mailovou adresu." >&2
  exit 1
fi

if [[ -z "$DISPLAY_NAME" ]]; then
  if [[ -t 0 ]]; then
    read -r -p "Zobrazované jméno odesílatele (volitelné, např. Jan Novák): " DISPLAY_NAME
  fi
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "Chyba: python3 není nainstalován." >&2
  exit 1
fi

if ! python3 -m venv --help >/dev/null 2>&1; then
  echo "Chyba: chybí modul python3-venv (na Ubuntu/Debianu: sudo apt install python3-venv)." >&2
  exit 1
fi

KEYRING_AVAILABLE=0
if [[ "$DRY_RUN" -eq 0 ]] && python3 "$SCRIPT_DIR/scripts/keyring.py" --check >/dev/null 2>&1; then
  KEYRING_AVAILABLE=1
fi

if [[ -z "$LOCAL_PASSWORD" ]]; then
  if [[ "$DRY_RUN" -eq 1 ]]; then
    LOCAL_PASSWORD="oauth2"
  elif [[ "$KEYRING_AVAILABLE" -eq 1 ]]; then
    LOCAL_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(18))')"
  else
    if [[ -t 0 ]]; then
      echo "POZOR: Zadejte jen lokální zástupné heslo (např. oauth2) — NE své ČVUT SSO heslo!"
      read -r -s -p "Lokální zástupné heslo [Enter = oauth2]: " LOCAL_PASSWORD
      echo
    fi
    LOCAL_PASSWORD="${LOCAL_PASSWORD:-oauth2}"
  fi
fi

CONFIG_ARGS=(
  --email "$EMAIL"
  --name "$DISPLAY_NAME"
  --client-id "$CLIENT_ID"
  --tenant "$TENANT"
  --imap-port "$IMAP_PORT"
  --smtp-port "$SMTP_PORT"
  --redirect-port "$REDIRECT_PORT"
)
if [[ -n "$EVOLUTION_SOURCES_DIR" ]]; then
  CONFIG_ARGS+=(--evolution-sources-dir "$EVOLUTION_SOURCES_DIR")
fi

if [[ "$DRY_RUN" -eq 1 ]]; then
  python3 "$SCRIPT_DIR/scripts/configure_evolution.py" "${CONFIG_ARGS[@]}" --dry-run
  echo "[dry-run] Venv by byl vytvořen v: $HOME/.local/share/$APP_DIR_NAME/venv"
  echo "[dry-run] Systemd služba by byla povolena a spuštěna: $SERVICE_NAME"
  exit 0
fi

if ! command -v systemctl >/dev/null 2>&1 || ! systemctl --user status >/dev/null 2>&1; then
  echo "Chyba: systemd --user není v této relaci dostupné." >&2
  exit 1
fi

if command -v ss >/dev/null 2>&1; then
  for port in "$IMAP_PORT" "$SMTP_PORT" "$REDIRECT_PORT"; do
    if ss -tln | grep -qE "[:.]${port}[[:space:]]"; then
      echo "Upozornění: port $port je již obsazený (pokud jde o předchozí běh tohoto skriptu, bude služba restartována)." >&2
    fi
  done
fi

# Quick DNS sanity check (common culprit when VPN uses strict EDNS/UDP filtering)
python3 - <<'PY' || true
import socket, time
t0 = time.monotonic()
try:
    socket.getaddrinfo("outlook.office365.com", 993, socket.AF_UNSPEC, socket.SOCK_STREAM)
    dt = time.monotonic() - t0
    if dt > 5.0:
        print(f"Upozornění: DNS překlad outlook.office365.com trval {dt:.1f}s (může souviset s VPN DNS).")
except OSError as exc:
    print(f"Upozornění: DNS překlad outlook.office365.com selhal ({exc}). Před přihlášením ověřte síť/VPN.")
PY

VENV_DIR="$HOME/.local/share/$APP_DIR_NAME/venv"
echo "-> Připravuji virtualenv v $VENV_DIR ..."
python3 -m venv "$VENV_DIR"
"$VENV_DIR/bin/pip" install --upgrade pip >/dev/null
"$VENV_DIR/bin/pip" install --upgrade emailproxy

echo "-> Zapisuji konfiguraci proxy, systemd jednotku a účet Evolutionu ..."
if [[ "$KEYRING_AVAILABLE" -eq 1 ]]; then
  CONFIG_ARGS+=(--store-keyring-password "$LOCAL_PASSWORD")
fi
python3 "$SCRIPT_DIR/scripts/configure_evolution.py" "${CONFIG_ARGS[@]}"

echo "-> Spouštím systemd --user službu $SERVICE_NAME ..."
systemctl --user daemon-reload
systemctl --user enable "$SERVICE_NAME"
systemctl --user restart "$SERVICE_NAME"

if systemctl --user list-unit-files evolution-source-registry.service >/dev/null 2>&1; then
  systemctl --user restart evolution-source-registry.service || true
fi

if [[ "$SKIP_AUTH" -eq 0 ]]; then
  echo "-> Spouštím jednorázovou OAuth2 autorizaci (otevře se prohlížeč) ..."
  python3 "$SCRIPT_DIR/scripts/authorize.py" \
    --email "$EMAIL" \
    --password "$LOCAL_PASSWORD" \
    --service "$SERVICE_NAME" \
    --port "$IMAP_PORT"
fi

cat <<EOF

Hotovo!
- V Evolutionu najdete účet "$EMAIL" (přes 127.0.0.1:$IMAP_PORT a 127.0.0.1:$SMTP_PORT).
EOF
if [[ "$KEYRING_AVAILABLE" -eq 1 ]]; then
  echo "- Lokální heslo pro 127.0.0.1 bylo automaticky uloženo do GNOME Keyring (Evolution se na něj nebude ptát)."
else
  echo "- Až se Evolution zeptá na heslo pro 127.0.0.1, zadejte lokální zástupné heslo (\"$LOCAL_PASSWORD\") a uložte ho do klíčenky."
fi
echo "- Stav proxy můžete kdykoli ověřit přes: ./scripts/status.sh"
