---
name: changelog-entries
description: Add or fix entries in a Keep a Changelog style CHANGELOG.md, written for users. Use for every change that users could notice, when resolving changelog merge conflicts, and before opening a pull request in a project that keeps a changelog.
---

# Changelog entries

The changelog follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/): newest version first,
each version a dated section, changes grouped under **Added**, **Changed**, **Deprecated**,
**Removed**, **Fixed** or **Security**.

- Add entries under `## [Unreleased]`, in the right group; create the group heading if it is missing.
- Write for users: what changed and why it matters to them, not which files or functions changed.
  "Alert cards have an × close button at the top right, as macOS banners do." not "Add _close_button
  to cards.py".
- One entry per user-visible change; a short bold lead is fine for big ones.
- Don't create version sections or change version headings yourself when the project's release
  tooling or CI does that. Old version sections describe their releases: leave their wording alone.
- When two branches both add entries, keep both when resolving the conflict, each in its group.
- After merging another branch in, check that your entries are still under Unreleased: a release that
  happened in between may have moved everything above them into a version section.
