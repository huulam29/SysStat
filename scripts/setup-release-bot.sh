#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<USAGE
usage: $0

One-time setup, by a repository admin, so CI can write versions and releases to main (DECISIONS.md D-039):
  - a deploy key with write access, "spike-log release bot (CI)", replacing any earlier one
  - its private half as the Actions secret RELEASE_DEPLOY_KEY (kept only in a temporary folder here)
  - deploy keys added to the bypass list of every branch ruleset
  - the 'release' label
Undo: delete the deploy key and the secret, and remove "Deploy keys" from the ruleset's bypass list.
USAGE
}

case "${1:-}" in
  "") ;;
  -h|--help) usage; exit 0 ;;
  *) usage >&2; exit 1 ;;
esac
cd "$(dirname "$0")/.."

TITLE="spike-log release bot (CI)"
OLD_TITLE="SysStat release bot (CI)"
REPO="$(gh repo view --json nameWithOwner -q .nameWithOwner)"
echo "Repository: $REPO"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
ssh-keygen -q -t ed25519 -N "" -C "spike-log-release-bot" -f "$TMP/key"

for id in $(gh api "repos/$REPO/keys" -q ".[] | select(.title == \"$TITLE\" or .title == \"$OLD_TITLE\") | .id"); do
  gh api -X DELETE "repos/$REPO/keys/$id" >/dev/null
  echo "Removed the previous release bot key ($id)."
done
gh repo deploy-key add "$TMP/key.pub" --repo "$REPO" --title "$TITLE" --allow-write
gh secret set RELEASE_DEPLOY_KEY --repo "$REPO" < "$TMP/key"

for id in $(gh api "repos/$REPO/rulesets" -q '.[] | select(.target == "branch") | .id'); do
  gh api "repos/$REPO/rulesets/$id" > "$TMP/ruleset.json"
  if python3 scripts/ruleset_bypass.py "$TMP/ruleset.json" > "$TMP/update.json"; then
    gh api -X PUT "repos/$REPO/rulesets/$id" --input "$TMP/update.json" >/dev/null
    echo "Ruleset $id: deploy keys may now bypass it."
  else
    echo "Ruleset $id: deploy keys could already bypass it."
  fi
done

gh label create release --repo "$REPO" --force --color 0E8A16 \
  --description "Merging this releases the new version (tag, GitHub release, Homebrew)"
echo "Done. Merges to main now get a version; label a pull request 'release' to release it."
