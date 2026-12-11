# Changelog

All notable changes to SysStat are recorded here, newest first.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

Add entries under **Unreleased** as you make changes, grouped as Added, Changed, Deprecated, Removed,
Fixed or Security. `scripts/release.sh X.Y.Z` turns that section into the version's section, dated,
uses it as the tag's release notes, and starts a new empty Unreleased section.

## [Unreleased]

### Added

- Menu bar app showing CPU and memory use (`C 23% M 61%`), with disk free, top apps, recent alerts,
  pause alerts and "Open dashboard" in its menu.
- Collector sampling CPU, memory (with memory pressure and swap) and disk free per volume every 5 s,
  with processes grouped under their parent `.app`.
- 7-day history in SQLite, written every 30 s: system usage, top apps by CPU and memory, and every
  active app's usage.
- Alerts through Notification Center when a threshold is crossed for a set time, with a cooldown:
  system CPU, memory, memory pressure, disk free, and per-app CPU and memory.
- Spike records naming the apps responsible for each threshold breach.
- Terminal dashboard (Textual) with Live, History, Alerts, Settings and Menu bar tabs.
- History tab: CPU and memory charts with a cursor, spike list, app rankings, and SysStat's own usage.
- Per-app history: press Enter on an app in Live or History to see its usage and spikes over
  1 hour to 7 days.
- Settings in `~/.config/sysstat/config.toml`, editable from the dashboard and reloaded without a restart.
- Menu bar tab to start and stop the menu bar app and turn start at login on or off (launchd agent).
- SysStat records its own CPU and memory use, so it can be checked if it ever contributes to a spike.
- Daily database cleanup: pruning past the retention period and compacting.
- Install with Homebrew (`brew tap huulam29/sysstat https://github.com/huulam29/SysStat`), or from a
  git checkout with `install.sh`.
- `sysstat --version`.
- CI: tests and lint on macOS, shell script checks, dependency vulnerability audit, and a full
  Homebrew install check; Dependabot updates.

[Unreleased]: https://github.com/huulam29/SysStat/commits/main
