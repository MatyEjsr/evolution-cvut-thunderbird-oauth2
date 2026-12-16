#!/usr/bin/env bash
set -euo pipefail

REPO_URL="https://github.com/MatyEjsr/evolution-cvut-thunderbird-oauth2.git"
TARBALL_URL="https://github.com/MatyEjsr/evolution-cvut-thunderbird-oauth2/archive/refs/heads/main.tar.gz"
INSTALL_BASE="${XDG_DATA_HOME:-$HOME/.local/share}/evolution-cvut-thunderbird-oauth2"
REPO_DIR="$INSTALL_BASE/repo"

mkdir -p "$INSTALL_BASE"

if command -v git >/dev/null 2>&1; then
  if [[ -d "$REPO_DIR/.git" ]]; then
    git -C "$REPO_DIR" pull --ff-only
  else
    rm -rf "$REPO_DIR"
    git clone --depth 1 "$REPO_URL" "$REPO_DIR"
  fi
elif command -v curl >/dev/null 2>&1 && command -v tar >/dev/null 2>&1; then
  TMP_ARCHIVE="$(mktemp)"
  trap 'rm -f "$TMP_ARCHIVE"' EXIT
  curl -fsSL "$TARBALL_URL" -o "$TMP_ARCHIVE"
  rm -rf "$REPO_DIR"
  mkdir -p "$REPO_DIR"
  tar -xzf "$TMP_ARCHIVE" -C "$REPO_DIR" --strip-components=1
else
  echo "Chyba: pro stažení je potřeba git nebo curl + tar." >&2
  exit 1
fi

exec "$REPO_DIR/install.sh" "$@"
