#!/usr/bin/env bash
set -euo pipefail

usage() {
  echo "usage: $0 [--no-agent]"
  echo "Create the virtual environment, link spike-log into ~/.local/bin and start the menu bar agent."
  echo "--no-agent skips the launchd agent (dashboard only, or run 'spike-log daemon' yourself)."
}

case "${1:-}" in
  ""|--no-agent) ;;
  -h|--help) usage; exit 0 ;;
  *) usage >&2; exit 1 ;;
esac

PROJECT_DIR="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$HOME/.local/bin"

if [ "$(uname)" != "Darwin" ]; then
  echo "spike-log only runs on macOS." >&2
  exit 1
fi
if ! command -v uv >/dev/null 2>&1; then
  echo "uv is required. Install it with: brew install uv" >&2
  exit 1
fi

echo "==> Installing Python dependencies"
(cd "$PROJECT_DIR" && uv sync --quiet)

echo "==> Linking spike-log into $BIN_DIR"
mkdir -p "$BIN_DIR"
chmod +x "$PROJECT_DIR/spike-log"
ln -sf "$PROJECT_DIR/spike-log" "$BIN_DIR/spike-log"
old_link="$BIN_DIR/sysstat"
if [ -L "$old_link" ] && [ ! -e "$old_link" ]; then
  rm "$old_link"
  echo "    Removed $old_link (the old name, SysStat)"
fi
case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *) echo "    Note: $BIN_DIR is not on your PATH. Add this to ~/.zshrc:"
     echo "    export PATH=\"\$HOME/.local/bin:\$PATH\"" ;;
esac

echo "==> Creating config"
"$PROJECT_DIR/spike-log" config

if [ "${1:-}" != "--no-agent" ]; then
  echo "==> Installing the menu bar agent"
  "$PROJECT_DIR/spike-log" install-agent
fi

echo "Done. Open the dashboard with: spike-log"
