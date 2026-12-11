#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
status=0
uv run ruff check "$@" src tests scripts || status=1
python3 scripts/check_comments.py || status=1
exit "$status"
