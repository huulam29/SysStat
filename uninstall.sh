#!/usr/bin/env bash
set -euo pipefail

usage() {
  echo "usage: $0 [--purge]"
  echo "Remove the launchd agent and the spike-log link. --purge also deletes config, history and logs."
}

case "${1:-}" in
  ""|--purge) ;;
  -h|--help) usage; exit 0 ;;
  *) usage >&2; exit 1 ;;
esac

PROJECT_DIR="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ -x "$PROJECT_DIR/.venv/bin/python" ]; then
  "$PROJECT_DIR/spike-log" uninstall-agent
else
  launchctl bootout "gui/$(id -u)/com.spike-log.agent" 2>/dev/null || true
  rm -f "$HOME/Library/LaunchAgents/com.spike-log.agent.plist"
fi

link="$HOME/.local/bin/spike-log"
if [ -L "$link" ]; then
  rm "$link"
  echo "Removed $link"
fi

if [ "${1:-}" = "--purge" ]; then
  rm -rf "$HOME/.config/spike-log" "$HOME/Library/Application Support/spike-log" "$HOME/Library/Logs/spike-log"
  echo "Removed config, history and logs."
else
  echo "Config and history kept. Use --purge to delete them too."
fi
