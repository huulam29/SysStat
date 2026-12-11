#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<USAGE
usage: $0 minor|major|patch|X.Y.Z

Choose this pull request's version yourself instead of the patch bump CI makes after the merge.
Moves CHANGELOG.md's Unreleased entries into a dated section for the new version and sets it in
pyproject.toml and uv.lock. Nothing is committed or pushed: review, commit, push.

Only needed for a minor or major version. Releasing is separate: label the pull request
'release', or run the CI workflow on main with "release" ticked (README.md, "Versions and releases").
USAGE
}

ARG="${1:-}"
cd "$(dirname "$0")/.."
case "$ARG" in
  -h|--help) usage; exit 0 ;;
  patch|minor|major) VERSION="$(python3 scripts/version.py next "$ARG")" ;;
  *)
    if [[ ! "$ARG" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
      usage >&2
      exit 1
    fi
    VERSION="$ARG"
    ;;
esac

[ "$(git branch --show-current)" != "main" ] || { echo "Make a branch first: main changes only through pull requests." >&2; exit 1; }
CURRENT="$(python3 scripts/version.py current)"
if [ "$CURRENT" = "$VERSION" ] || [ "$(printf '%s\n%s\n' "$CURRENT" "$VERSION" | sort -V | tail -1)" != "$VERSION" ]; then
  echo "$VERSION is not newer than the current version, $CURRENT." >&2
  exit 1
fi
if git rev-parse -q --verify "refs/tags/v$VERSION" >/dev/null \
   || git ls-remote --exit-code --tags origin "refs/tags/v$VERSION" >/dev/null 2>&1; then
  echo "Tag v$VERSION already exists." >&2
  exit 1
fi
if ! python3 scripts/changelog.py check; then
  echo "CHANGELOG.md: list this pull request's changes under '## [Unreleased]' first." >&2
  exit 1
fi

python3 scripts/version.py bump "$VERSION" >/dev/null
echo "Version $VERSION set (was $CURRENT). Changed:"
git status --short
echo "Commit and push. After the merge CI keeps this version (no patch bump)."
