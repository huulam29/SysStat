#!/usr/bin/env bash
# One-time setup so CI can write versions and releases to main. Run by a repository admin:
#   scripts/setup-release-bot.sh
# The repository's ruleset lets only admins change any branch, and CI's own token can't. This creates
# a deploy key with write access for CI ("SysStat release bot"), stores its private half as the Actions
# secret RELEASE_DEPLOY_KEY (it never touches disk outside a temporary folder, deleted at the end),
# adds "deploy keys" to the bypass list of every branch ruleset, and creates the `release` label.
# Running it again replaces the key (a rotation). Undo: delete the deploy key and the secret, and remove
# "Deploy keys" from the ruleset's bypass list (Settings > Rules).
# Note: any deploy key with write access can then bypass the rules; this repository has no others.
set -euo pipefail
cd "$(dirname "$0")/.."

TITLE="SysStat release bot (CI)"
REPO="$(gh repo view --json nameWithOwner -q .nameWithOwner)"
echo "Repository: $REPO"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
ssh-keygen -q -t ed25519 -N "" -C "sysstat-release-bot" -f "$TMP/key"

for id in $(gh api "repos/$REPO/keys" -q ".[] | select(.title == \"$TITLE\") | .id"); do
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
