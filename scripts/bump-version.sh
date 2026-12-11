#!/usr/bin/env bash
# Prepare a new version on a branch, for a pull request. CI releases it once it is merged to main.
#   scripts/bump-version.sh 0.3.0
# Moves CHANGELOG.md's Unreleased entries into a dated 0.3.0 section and sets 0.3.0 in pyproject.toml,
# uv.lock and Formula/sysstat.rb (tag v0.3.0). Nothing is committed or pushed: review, commit, push and
# open a pull request. After the merge, CI sees that v0.3.0 has no tag yet, tags the merge commit and
# publishes the GitHub release with the changelog section as its notes; `brew upgrade` then gets it.
set -euo pipefail

VERSION="${1:-}"
if [[ ! "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "usage: $0 X.Y.Z" >&2
  exit 1
fi
cd "$(dirname "$0")/.."

[ "$(git branch --show-current)" != "main" ] || { echo "Make a branch first: main changes only through pull requests." >&2; exit 1; }
CURRENT="$(sed -nE 's/^version = "([^"]+)"/\1/p' pyproject.toml)"
if [ "$CURRENT" = "$VERSION" ] || [ "$(printf '%s\n%s\n' "$CURRENT" "$VERSION" | sort -V | tail -1)" != "$VERSION" ]; then
  echo "$VERSION is not newer than the current version, $CURRENT." >&2
  exit 1
fi
if git rev-parse -q --verify "refs/tags/v$VERSION" >/dev/null \
   || git ls-remote --exit-code --tags origin "refs/tags/v$VERSION" >/dev/null 2>&1; then
  echo "Tag v$VERSION already exists." >&2
  exit 1
fi
if ! uv run -q --no-project python scripts/changelog.py check; then
  echo "CHANGELOG.md: list this version's changes under '## [Unreleased]' first." >&2
  exit 1
fi

REPO_URL="$(git remote get-url origin)"
REPO_URL="${REPO_URL%.git}"
REPO_URL="${REPO_URL/git@github.com:/https://github.com/}"

uv run -q --no-project python scripts/changelog.py release "$VERSION" "$(date +%F)" "$REPO_URL" >/dev/null
sed -i '' -E "s/^version = \"[^\"]+\"/version = \"$VERSION\"/" pyproject.toml
uv lock -q
sed -i '' -E "s/(^  url \".*\", tag: \")v[^\"]+\"/\1v$VERSION\"/" Formula/sysstat.rb
grep -q "tag: \"v$VERSION\"" Formula/sysstat.rb || { echo "Could not set the tag in Formula/sysstat.rb." >&2; exit 1; }

echo "Version $VERSION prepared (was $CURRENT). Changed:"
git status --short
echo "Next: commit, push, open a pull request. CI tags v$VERSION and publishes the release after the merge."
