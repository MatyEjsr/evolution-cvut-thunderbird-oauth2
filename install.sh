#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR_NAME="evolution-cvut-thunderbird-oauth2"
SERVICE_NAME="evolution-cvut-oauth2-proxy.service"

EMAIL=""
DISPLAY_NAME=""
LOCAL_PASSWORD=""
EXPLICIT_LOCAL_PASSWORD=0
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
  --local-password HESLO       Lokální zástupné heslo (NE vaše ČVUT SSO heslo)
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

require_arg() {
  if [[ $# -lt 2 || -z "${2:-}" ]]; then
    echo "Chyba: volba $1 vyžaduje hodnotu." >&2
    usage >&2
    exit 2
  fi
}

prompt_tty() {
  local prompt="$1"
  local varname="$2"
  local silent="${3:-0}"
  local val=""
  if [[ -t 0 ]]; then
    if [[ "$silent" -eq 1 ]]; then
      read -r -s -p "$prompt" val
      echo
    else
      read -r -p "$prompt" val
    fi
  elif [[ -r /dev/tty ]]; then
    if [[ "$silent" -eq 1 ]]; then
      read -r -s -p "$prompt" val </dev/tty
      echo >/dev/tty
    else
      read -r -p "$prompt" val </dev/tty
    fi
  else
    return 1
  fi
  printf -v "$varname" '%s' "$val"
  return 0
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --email) require_arg "$1" "${2:-}"; EMAIL="$2"; shift 2 ;;
    --name) require_arg "$1" "${2:-}"; DISPLAY_NAME="$2"; shift 2 ;;
    --local-password) require_arg "$1" "${2:-}"; LOCAL_PASSWORD="$2"; EXPLICIT_LOCAL_PASSWORD=1; shift 2 ;;
    --client-id) require_arg "$1" "${2:-}"; CLIENT_ID="$2"; shift 2 ;;
    --tenant) require_arg "$1" "${2:-}"; TENANT="$2"; shift 2 ;;
    --imap-port) require_arg "$1" "${2:-}"; IMAP_PORT="$2"; shift 2 ;;
    --smtp-port) require_arg "$1" "${2:-}"; SMTP_PORT="$2"; shift 2 ;;
    --redirect-port) require_arg "$1" "${2:-}"; REDIRECT_PORT="$2"; shift 2 ;;
    --evolution-sources-dir) require_arg "$1" "${2:-}"; EVOLUTION_SOURCES_DIR="$2"; shift 2 ;;
    --skip-auth) SKIP_AUTH=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Neznámá volba: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [[ -z "$EMAIL" ]]; then
  if ! prompt_tty "Zadejte e-mailovou adresu (např. uzivatel@cvut.cz): " EMAIL 0; then
    echo "Chyba: v neinteraktivním režimu je nutné zadat --email." >&2
    exit 2
  fi
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "Chyba: python3 není nainstalován." >&2
  exit 1
fi

if ! python3 - "$EMAIL" "$IMAP_PORT" "$SMTP_PORT" "$REDIRECT_PORT" <<'PY'
import sys
email = sys.argv[1]
if not email or "@" not in email or any(ch.isspace() or ch in "[]" for ch in email):
    print("Chyba: neplatná e-mailová adresa.", file=sys.stderr)
    sys.exit(2)
ports = []
for name, raw in zip(("imap-port", "smtp-port", "redirect-port"), sys.argv[2:5]):
    try:
        p = int(raw)
    except ValueError:
        print(f"Chyba: --{name} musí být číslo.", file=sys.stderr)
        sys.exit(2)
    if not (1024 <= p <= 65535):
        print(f"Chyba: --{name} musí být v rozsahu 1024..65535.", file=sys.stderr)
        sys.exit(2)
    ports.append(p)
if len(set(ports)) != 3:
    print("Chyba: --imap-port, --smtp-port a --redirect-port musí být navzájem různé.", file=sys.stderr)
    sys.exit(2)
PY
then
  exit 2
fi

if [[ -z "$DISPLAY_NAME" ]]; then
  prompt_tty "Zobrazované jméno odesílatele (volitelné, např. Jan Novák): " DISPLAY_NAME 0 || true
fi

if ! python3 -m venv --help >/dev/null 2>&1; then
  echo "Chyba: chybí modul python3-venv (na Ubuntu/Debianu: sudo apt install python3-venv)." >&2
  exit 1
fi

KEYRING_AVAILABLE=0
if [[ "$DRY_RUN" -eq 0 ]] && python3 "$SCRIPT_DIR/scripts/keyring.py" --check >/dev/null 2>&1; then
  KEYRING_AVAILABLE=1
fi

MANIFEST_FILE="$HOME/.config/$APP_DIR_NAME/manifest.json"
EXISTING_IMAP_UID=""
if [[ -f "$MANIFEST_FILE" ]]; then
  EXISTING_IMAP_UID="$(python3 - "$MANIFEST_FILE" "$EMAIL" <<'PY' 2>/dev/null || true
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
if data.get("email") == sys.argv[2]:
    print((data.get("source_uids") or {}).get("imap") or "")
PY
)"
fi

EXISTING_KEYRING_PW=""
if [[ "$KEYRING_AVAILABLE" -eq 1 && -n "$EXISTING_IMAP_UID" ]]; then
  EXISTING_KEYRING_PW="$(python3 "$SCRIPT_DIR/scripts/keyring.py" --lookup "$EXISTING_IMAP_UID" 2>/dev/null || true)"
fi

CLEAR_TOKENS=0
if [[ "$EXPLICIT_LOCAL_PASSWORD" -eq 1 ]]; then
  if [[ -n "$EXISTING_KEYRING_PW" && "$LOCAL_PASSWORD" != "$EXISTING_KEYRING_PW" ]]; then
    CLEAR_TOKENS=1
  fi
elif [[ "$DRY_RUN" -eq 1 ]]; then
  LOCAL_PASSWORD="oauth2"
elif [[ -n "$EXISTING_KEYRING_PW" ]]; then
  LOCAL_PASSWORD="$EXISTING_KEYRING_PW"
elif [[ "$KEYRING_AVAILABLE" -eq 1 ]]; then
  LOCAL_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(18))')"
else
  echo "POZOR: Zadejte jen lokální zástupné heslo (např. oauth2) — NE své ČVUT SSO heslo!"
  prompt_tty "Lokální zástupné heslo [Enter = oauth2]: " LOCAL_PASSWORD 1 || true
  LOCAL_PASSWORD="${LOCAL_PASSWORD:-oauth2}"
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
if [[ "$CLEAR_TOKENS" -eq 1 ]]; then
  CONFIG_ARGS+=(--clear-tokens)
fi

if [[ "$DRY_RUN" -eq 1 ]]; then
  python3 "$SCRIPT_DIR/scripts/configure_evolution.py" "${CONFIG_ARGS[@]}" --dry-run
  echo "[dry-run] Venv by byl vytvořen v: $HOME/.local/share/$APP_DIR_NAME/venv"
  echo "[dry-run] Systemd služba by byla povolena a spuštěna: $SERVICE_NAME"
  exit 0
fi

if ! command -v systemctl >/dev/null 2>&1 || ! systemctl --user show-environment >/dev/null 2>&1; then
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
  CONFIG_ARGS+=(--store-keyring-from-env)
fi
EVOLUTION_OAUTH2_LOCAL_PASSWORD="$LOCAL_PASSWORD" \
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
  EVOLUTION_OAUTH2_LOCAL_PASSWORD="$LOCAL_PASSWORD" \
    python3 "$SCRIPT_DIR/scripts/authorize.py" \
      --email "$EMAIL" \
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
  echo "- Až se Evolution zeptá na heslo pro 127.0.0.1, zadejte své zvolené lokální zástupné heslo a uložte ho do klíčenky."
fi
echo "- Stav proxy můžete kdykoli ověřit přes: ./scripts/status.sh"
