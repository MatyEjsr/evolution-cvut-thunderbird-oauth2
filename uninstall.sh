#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVICE_NAME="evolution-cvut-oauth2-proxy.service"

DRY_RUN=0
EVOLUTION_SOURCES_DIR=""

usage() {
  cat <<'EOF'
Použití: ./uninstall.sh [--dry-run] [--evolution-sources-dir DIR]

Zastaví a odebere pouze soubory, systemd jednotku a účet v Evolutionu vytvořené tímto instalátorem.
Ostatní účty v Evolutionu zůstanou nedotčené.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY_RUN=1; shift ;;
    --evolution-sources-dir)
      if [[ $# -lt 2 || -z "${2:-}" ]]; then
        echo "Chyba: volba $1 vyžaduje cestu." >&2
        usage >&2
        exit 2
      fi
      EVOLUTION_SOURCES_DIR="$2"
      shift 2
      ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Neznámá volba: $1" >&2; usage >&2; exit 2 ;;
  esac
done

ARGS=(--uninstall)
if [[ "$DRY_RUN" -eq 1 ]]; then
  ARGS+=(--dry-run)
fi
if [[ -n "$EVOLUTION_SOURCES_DIR" ]]; then
  ARGS+=(--evolution-sources-dir "$EVOLUTION_SOURCES_DIR")
fi

if [[ "$DRY_RUN" -eq 0 ]] && command -v systemctl >/dev/null 2>&1; then
  if systemctl --user show-environment >/dev/null 2>&1; then
    systemctl --user disable --now "$SERVICE_NAME" 2>/dev/null || true
  fi
fi

python3 "$SCRIPT_DIR/scripts/configure_evolution.py" "${ARGS[@]}"

if [[ "$DRY_RUN" -eq 0 ]] && command -v systemctl >/dev/null 2>&1; then
  if systemctl --user show-environment >/dev/null 2>&1; then
    systemctl --user daemon-reload
    systemctl --user restart evolution-source-registry.service 2>/dev/null || true
  fi
fi

echo "Odinstalace dokončena."
