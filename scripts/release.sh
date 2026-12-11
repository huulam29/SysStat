#!/usr/bin/env bash
# Cut a release that `brew install sysstat` / `brew upgrade sysstat` will pick up.
#   scripts/release.sh 0.2.0
#   scripts/release.sh --formula-only 0.2.0   (tag already pushed: only update the formula)
# Steps: move CHANGELOG.md's Unreleased entries into a dated X.Y.Z section (or, if the pull request
# already wrote an X.Y.Z section, use that one as it is), set the version in
# pyproject.toml + uv.lock, commit, tag vX.Y.Z (with the changelog notes), push main and the tag,
# download GitHub's archive for the tag, write its URL and sha256 into Formula/sysstat.rb, commit, push.
# Run on an up-to-date, clean main branch. The repository must be public for the archive download
# (and for other people's `brew install`).
set -euo pipefail

FORMULA_ONLY=0
if [ "${1:-}" = "--formula-only" ]; then
  FORMULA_ONLY=1
  shift
fi
VERSION="${1:-}"
if [[ ! "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "usage: $0 X.Y.Z" >&2
  exit 1
fi
TAG="v$VERSION"
cd "$(dirname "$0")/.."

[ "$(git branch --show-current)" = "main" ] || { echo "Switch to main first." >&2; exit 1; }
[ -z "$(git status --porcelain)" ] || { echo "Working tree is not clean." >&2; exit 1; }
git fetch -q origin
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] || { echo "main is not in sync with origin/main." >&2; exit 1; }
if [ "$FORMULA_ONLY" = 0 ]; then
  git rev-parse -q --verify "refs/tags/$TAG" >/dev/null && { echo "Tag $TAG already exists." >&2; exit 1; }
else
  git ls-remote --exit-code --tags origin "refs/tags/$TAG" >/dev/null || { echo "Tag $TAG is not on origin." >&2; exit 1; }
fi

REPO_URL="$(git remote get-url origin)"
REPO_URL="${REPO_URL%.git}"
REPO_URL="${REPO_URL/git@github.com:/https://github.com/}"

if [ "$FORMULA_ONLY" = 0 ]; then
  echo "==> Version $VERSION"
  NOTES="$(mktemp)"
  trap 'rm -f "$NOTES"' EXIT
  if uv run -q --no-project python scripts/changelog.py notes "$VERSION" > "$NOTES"; then
    if uv run -q --no-project python scripts/changelog.py check; then
      echo "CHANGELOG.md has a $VERSION section and entries under Unreleased: move them into a section first." >&2
      exit 1
    fi
    echo "Using CHANGELOG.md's existing $VERSION section."
  elif uv run -q --no-project python scripts/changelog.py check; then
    uv run -q --no-project python scripts/changelog.py release "$VERSION" "$(date +%F)" "$REPO_URL" > "$NOTES"
  else
    echo "CHANGELOG.md: add this release's changes under '## [Unreleased]' first." >&2
    exit 1
  fi
  sed -i '' -E "s/^version = \"[^\"]+\"/version = \"$VERSION\"/" pyproject.toml
  uv lock -q
  uv run -q pytest -q
  git diff --quiet || git commit -q -am "Release $TAG"  # nothing to commit if already at this version
  { echo "SysStat $VERSION"; echo; cat "$NOTES"; } | git tag -a --cleanup=whitespace "$TAG" -F -  # keep "### Added" headings
  git push -q origin main "$TAG"
fi

echo "==> Formula checksum"
ARCHIVE="$REPO_URL/archive/refs/tags/$TAG.tar.gz"
SHA=""
for _ in 1 2 3 4 5; do  # GitHub can take a moment to serve a new tag's archive
  if SHA="$(curl -fsSL "$ARCHIVE" | shasum -a 256 | cut -d' ' -f1)" && [ -n "$SHA" ]; then break; fi
  sleep 3
done
if [ -z "$SHA" ] || [ "$SHA" = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855" ]; then
  echo "Could not download $ARCHIVE (is the repository public?). Tag $TAG is pushed;" >&2
  echo "rerun the formula update later with: scripts/release.sh --formula-only $VERSION" >&2
  exit 1
fi
sed -i '' -E "s|^  url \".*\"|  url \"$ARCHIVE\"|; s|^  sha256 \".*\"|  sha256 \"$SHA\"|" Formula/sysstat.rb
git commit -q -am "Formula: sysstat $VERSION"
git push -q origin main
echo "Released $TAG. Users get it with: brew update && brew upgrade sysstat"
