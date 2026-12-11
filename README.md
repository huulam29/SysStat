# spike-log
I create this project to solve 2 main issue:
- When Mac storage is full, the native alert shows `disk almost full` is too late. At the time I see
the alert, the system is frozen. 
- I want to see which app or service has been spiking my CPU, memory, disk constantly in last couple days

A Mac slows down, its fans spin up, or memory runs out, and by the time you look, whatever caused it
is gone. spike-log is a small macOS menu bar app that keeps watching so you don't have to: it alerts
you when CPU, memory or disk stays past a limit, and keeps a log of every spike with **the apps that
caused it**, so you can look back afterwards and see what happened.

**Why it exists.** Slowdowns are usually short and rarely happen while you're watching. A burst of
CPU from a background indexer, a browser tab that slowly eats gigabytes, a build that pins every
core for a minute: each is easy to fix once you know which app it was, and hard to catch in the act.
spike-log was built to answer one question after the fact: *what was my Mac doing just then?*

**What it does.**

- **Menu bar:** CPU and memory at a glance, and the apps using the most right now.
- **Alerts that stay:** a card at the top right of the screen when a limit is crossed for a while,
  naming the app behind it. It stays until you dismiss it, so you don't miss it while you're away.
- **History:** 7 days of per-app CPU and memory, with each spike's start, peak and end, browsable in a
  terminal dashboard. Open any app to see its history, or quit it (always after you confirm).
- **Light:** about half a percent of one core and ~45 MB, measured and recorded by spike-log itself
  (see "Staying out of the way").

How it is built, and why: see [ARCHITECTURE.md](ARCHITECTURE.md).

## Install

### With Homebrew

```bash
brew tap huulam29/spike-log https://github.com/huulam29/SysStat
brew trust --formula huulam29/spike-log/spike-log
brew install spike-log
```

Homebrew installs only from taps and formulae you trust; `brew trust --formula` trusts this one formula,
not everything in the tap. On an older Homebrew that answers "Unknown command: trust",
skip that line: it doesn't need it.

Then run `spike-log`, and start the menu bar app from its **Menu bar** tab (or `spike-log start`;
`spike-log install-agent` to start it at login). Homebrew does not start it for you.

- Upgrade: `brew update && brew upgrade spike-log`, then `spike-log stop && spike-log start`.
- Uninstall: `spike-log stop && spike-log uninstall-agent`, then `brew uninstall spike-log`.
  Settings and history stay in `~/.config/spike-log` and `~/Library/Application Support/spike-log`.

Homebrew builds the formula from source, so it needs current Command Line Tools
(Software Update, or `xcode-select --install`).

### Coming from SysStat

spike-log was called SysStat before 0.3.0. The first `spike-log` command you run moves your settings,
history and logs to their new folders, replaces the old login item with the new one (if start at
login was on), and stops the old menu bar app. With Homebrew, `brew update && brew upgrade` installs
`spike-log` in place of `sysstat` (if Homebrew refuses the tap, run
`brew trust --formula huulam29/sysstat/spike-log` first); from a git checkout, pull and run `./install.sh` again.

### From a git checkout

```bash
./install.sh            # venv via uv, `spike-log` in ~/.local/bin, menu bar agent at login
./install.sh --no-agent # skip the agent
```

Requires macOS and [uv](https://docs.astral.sh/uv/) (`brew install uv`). Use one method or the other,
not both: each puts its own `spike-log` on your PATH.

## Use

| Command | What it does |
|---|---|
| `spike-log` | Open the dashboard (Live, History, Alerts, Settings, Menu bar tabs; keys 1-5, q to quit) |
| `spike-log start` / `stop` | Start or stop the menu bar app (e.g. after "Quit spike-log") |
| `spike-log status` | Whether the menu bar app runs, start at login, file locations |
| `spike-log daemon` | Run the collector + menu bar in the foreground (`--headless` for no menu bar) |
| `spike-log install-agent` / `uninstall-agent` | Turn start at login on / off |
| `spike-log config` | Print the config file path |
| `spike-log cleanup` | Delete expired history and compact the database now (also runs daily on its own) |

**Live tab:** the Owner column shows which user each app runs as; an app whose processes run as
two users (say, you and root) gets a row for each. Press **s** to sort by CPU or memory, and **r**
to hide or show the apps that run as root.

**Kill an app:** press **k** (Kill-it) on an app in the Live table, or press Enter on it and use the
**Kill-it** button (or **k**) on its history screen. spike-log shows
the processes it would end and waits for you to confirm (Cancel is the default). It asks the app to
quit as ⌘Q does, so the app can ask to save; if it is still running after 5 seconds, you can choose
**Force Quit**, which ends it at once and loses unsaved work. Desktop and system processes, spike-log
itself, the terminal running the dashboard and other users' processes are refused. Every quit is
listed in the Alerts tab. spike-log never quits anything on its own.

**One app's history:** press **Enter** on an app in the Live table, in History's ranking tabs, or on
a per-app spike. A full screen shows that app's CPU and memory for the last 1h / 6h / 24h / 3d / 7d
(pick with the range selector), its averages and peaks with times, and every spike it was involved
in. Esc goes back.

In **History**, pick 1h / 24h / 7d, click the chart and use ←/→ (shift for ×10) to see the top
apps at any recorded moment, or select a spike to see the apps at its peak. The ranking tabs list
apps by peak/average CPU and memory over the range.

The **Menu bar** tab explains what the menu bar app does, shows whether it is running, and has
Start / Stop buttons and a "start at login" switch. Opening the dashboard never starts it by itself.

The menu bar shows `C 23% M 61%`; its menu has disk space, top apps, recent alerts, pause alerts,
open dashboard and edit config.

## How it works

- One background process (`launchd` agent `com.spike-log.agent`) samples every 5 s, evaluates alert
  rules, updates the menu bar, and every 30 s writes a history row: system averages plus the top 5
  apps by CPU and by memory. Helper processes are grouped under their `.app` (all Chrome helpers
  count as "Google Chrome"). For per-app history it also records every app using at least 0.5% CPU or
  50 MB of memory (configurable in Settings); below both it counts as idle. About 9 MB per week.
- **Every process counts, including the system's.** Your own processes are read directly; other users'
  processes (WindowServer, Spotlight's `mds_stores`, Time Machine's `backupd`, ...) are read through
  macOS's `/bin/ps`, which is installed with the rights to see them. CPU that no process accounts for
  (kernel work, and processes that start and finish between two samples) is listed as
  **(kernel & short-lived)**, so a spike is never pinned on the wrong app. Turn system processes off in
  Settings if you prefer (saves about 0.3% of one core).
- **Memory per app is its footprint**, the figure Activity Monitor shows (it includes compressed and
  swapped memory and doesn't count shared memory twice). System processes read through `ps` show
  their resident memory instead.
- **Disk free is what Finder shows** as available, including space macOS frees on demand (purgeable).
  Network shares are not checked (a share whose server has gone away could block the check).
- Once a day (and at start-up if a day has passed) the agent cleans the database: deletes rows older
  than the retention period, compacts the file and truncates the write-ahead log.
- An alert fires when a value stays past its threshold for *N* seconds, then waits a cooldown
  before repeating. It appears as a card at the top right of the screen that **stays until you
  dismiss it** with Dismiss or the × in its corner (or click "Open dashboard"); a repeat of the same alert updates its card, and at most
  4 are shown (all are kept in the menu's Recent alerts and the Alerts tab). To get macOS banners
  instead, turn off "Keep alerts on screen until dismissed" in Settings. Cards don't follow Focus /
  Do Not Disturb. Each sustained breach is also stored as a *spike* with the apps on top at its peak
  (recorded even while alerts are paused). A spike ends once the value has stayed below the threshold
  for 10 s (a single dip doesn't split it), and at the last sample before the Mac went to sleep.
- Settings are checked when the file is loaded: a value out of range (for example a 0 s sample
  interval) is ignored with a line in the log, and the default is used.
- Default rules: CPU > 85% for 30 s; memory > 90% for 30 s or memory pressure critical; any volume
  < 10% free; one app > 80% CPU for 2 min; one app > 4 GB memory for 30 s.

## Staying out of the way

A monitor shouldn't be one of the things it reports. Measured on an M-series Mac with ~500 processes:

| Part | CPU (% of one core) | Memory |
|---|---|---|
| Menu bar app (always on) | ~0.5–0.6% (~0.2–0.3% with system processes off) | ~45 MB footprint (Python + AppKit) |
| Dashboard, Live tab | ~1.2% | ~55 MB, only while open |
| Dashboard, other tabs | ~0.1–0.3% | |

How: one system call per own process per sample (`proc_pid_rusage`, verified at start-up against
psutil), one `ps` run for the system's processes, free disk space looked up once a minute, all of it
on a background thread so the menu bar never waits for it; the dropdown is filled only when you open it, the
title is redrawn only when it changes, timer wake-ups are batched with other timers by macOS, and the
agent runs at "utility" QoS and nice 5 so it yields to your apps. Dashboard tabs only refresh while
visible. The Menu bar tab shows spike-log's own usage live, and spike-log's processes are listed as
"spike-log" (not "python") in the Live table and history.

spike-log's own usage is also **recorded** with every history row (kept 7 days, like the rest):
the menu bar app's exact CPU over the interval and its memory, plus all spike-log processes together
(including an open dashboard). See it in **History › spike-log itself** (chart, average, peaks and when
they happened) and as a 7-day summary in the Menu bar tab. An interval above 5% CPU is also logged as a
warning in `~/Library/Logs/spike-log/spike-log.log`.

## Files

| Path | Contents |
|---|---|
| `~/.config/spike-log/config.toml` | Settings (reloaded automatically by the agent) |
| `~/Library/Application Support/spike-log/history.db` | SQLite history, pruned to 7 days |
| `~/Library/Logs/spike-log/` | Agent logs (errors, alerts, state changes; `SPIKE_LOG_DEBUG=1` for more) |

## Uninstall

```bash
./uninstall.sh          # keeps config and history
./uninstall.sh --purge  # deletes them too
```

## Development

```bash
uv run pytest      # tests
scripts/lint.sh    # ruff and the comment check (--fix applies ruff's safe fixes)
```

CI runs both on every pull request and fails it on a test failure or any lint finding. The ruff rules are
in `pyproject.toml` under `[tool.ruff]`. The code has no explanatory comments: the reasons behind it are
numbered in [DECISIONS.md](DECISIONS.md), and a line that needs one cites it, like `# D-014`.

AI agents (and people) working on spike-log: see [AGENTS.md](AGENTS.md) for the rules of the road.

### Changelog

[CHANGELOG.md](CHANGELOG.md) lists every version, newest at the top, each with its date and what was
Added, Changed or Fixed. Every pull request records its changes under **Unreleased**; CI moves them into
the version's section after the merge (below).

The version is shown by `spike-log --version` and `spike-log status`, in the dashboard's header, and at the
bottom of the menu bar menu. `spike-log status` and the dashboard's Menu bar tab also show the version the
menu bar app is running, and say so when it is older than the installed one (after an upgrade it keeps
running until it is restarted).

### Versions and releases

Every merge to `main` gets a version; only some are **released** (tagged, published on GitHub and
installed by `brew upgrade`). CI does both. Nobody pushes to `main` by hand.

**Version, after every merge** (CI job `version`):

| The pull request... | Version after the merge |
|---|---|
| didn't change the version (the usual case) | next **patch**: 0.2.0 → 0.2.1 |
| chose its own with `scripts/bump-version.sh minor` (or `major`, or `X.Y.Z`) | that version, not bumped again |

The Unreleased changelog entries move into the new version's dated section; if the pull request listed
none, its title becomes the entry. The release bot commits this to `main` as `Version X.Y.Z [skip ci]`.

**Release, only when asked** (CI jobs `release` and `released`). Either:

- add the **`release`** label to the pull request before merging it, or
- run the workflow by hand: Actions › CI › Run workflow, branch `main`, tick **release**. This releases
  the version currently on `main` (for example several patch versions' worth of merges at once).

A release tags `vX.Y.Z`, publishes the GitHub release with the version's changelog section as its notes,
points the Homebrew formula at the new tag (bot commit `Formula: spike-log X.Y.Z [skip ci]`), then checks
that `brew tap` + `brew install spike-log` installs that version. Users get it with
`brew update && brew upgrade spike-log`. Versions that aren't released stay in the changelog and are
included in the next release's code. Releasing a version that is already tagged does nothing.

To choose a minor or major version, on your branch, with the changes listed under Unreleased:

```bash
scripts/bump-version.sh minor
```

**One-time setup** (done once per repository, by an admin): the repository's rules let only admins
change any branch, so CI writes to `main` with its own deploy key, which the rules let through.

```bash
scripts/setup-release-bot.sh
```

It creates the deploy key "spike-log release bot (CI)" with write access, stores it as the Actions secret
`RELEASE_DEPLOY_KEY`, adds deploy keys to the ruleset's bypass list and creates the `release` label.
Until it has run, the `version` job fails with a message saying so; re-run it afterwards.
