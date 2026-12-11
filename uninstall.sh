#!/usr/bin/env bash
# Remove the launchd agent and the `sysstat` link. Keeps config and history unless --purge is given.
set -euo pipefail

PROJECT_DIR="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ -x "$PROJECT_DIR/.venv/bin/python" ]; then
  "$PROJECT_DIR/sysstat" uninstall-agent
else
  launchctl bootout "gui/$(id -u)/com.sysstat.agent" 2>/dev/null || true
  rm -f "$HOME/Library/LaunchAgents/com.sysstat.agent.plist"
fi

link="$HOME/.local/bin/sysstat"
if [ -L "$link" ]; then
  rm "$link"
  echo "Removed $link"
fi

if [ "${1:-}" = "--purge" ]; then
  rm -rf "$HOME/.config/sysstat" "$HOME/Library/Application Support/sysstat" "$HOME/Library/Logs/sysstat"
  echo "Removed config, history and logs."
else
  echo "Config and history kept. Use --purge to delete them too."
fi
