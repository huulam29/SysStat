# spike-log architecture

spike-log is a macOS-only system monitor in the spirit of Stats / iStat Menus: CPU, memory and disk in
the menu bar, threshold alerts in Notification Center, and a terminal dashboard. Its distinguishing
feature is a 7-day history of **which apps** caused each spike, browsable per app.

This document describes how it is built and the main decisions behind it, with the reason for each.
Smaller decisions, the ones that would otherwise be comments in the code, are numbered in
[DECISIONS.md](DECISIONS.md); the code refers to them as `# D-014`. The rules that never change are in
[PRINCIPLES.md](PRINCIPLES.md). Usage is in [README.md](../README.md) and [guides/usage.md](guides/usage.md).

## 1. Overview

```
Menu bar app (one background process: spike-log daemon, optionally started at login by launchd)
  Collector (psutil, sysctl) ──► Monitor.tick() every 5 s
                                   ├─► alert Engine ──► macOS notification (osascript)
                                   ├─► menu bar title / dropdown (rumps, AppKit)
                                   ├─► every 30 s: history row ──► Store (SQLite, WAL)
                                   └─► hourly prune, daily cleanup (VACUUM)

Dashboard (Textual, only while open: spike-log)
  Live tab ──► its own Collector, every 2 s
  History, Alerts, Menu bar tabs ──► Store, read-only
  Enter on an app ──► app history screen
  Settings tab ──► config.toml ──► reloaded by the menu bar app on its next tick
```

Two processes, one database, one config file:

| Process | Role | Started by |
|---|---|---|
| **Menu bar app** (`spike-log daemon`) | Samples, alerts, records history, shows the menu bar item | launchd at login, `spike-log start`, or the dashboard's Menu bar tab |
| **Dashboard** (`spike-log`) | Viewer and settings editor | The user, in a terminal |

The dashboard never needs the daemon to be running (its Live tab samples on its own), and the daemon
never needs the dashboard.

### 1.1 How it works, in brief

What a user sees, in one place; the sections below give the design behind each point.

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

## 2. Technology decisions

| Decision | Choice | Why |
|---|---|---|
| Language | **Python core** + a small **bash launcher** (`./spike-log`) | Textual (the requested TUI framework) is Python, so one language for everything. psutil gives per-process data directly; parsing `top`/`ps`/`vm_stat` in bash would be fragile. Bash only resolves the project path and runs the venv's Python. |
| TUI | **Textual** + **textual-plotext** for charts | Requested by the user; plotext draws line charts in the terminal. |
| Menu bar | **rumps** (PyObjC) | Lets the same Python process own the menu bar item; no separate Swift app. |
| Metrics | **psutil**, plus `sysctl kern.memorystatus_vm_pressure_level` via ctypes | psutil covers CPU, memory, swap, disks, processes. Memory pressure is macOS-specific and read with one syscall. |
| Storage | **SQLite** (stdlib `sqlite3`), **WAL** mode | No server; fast time-range queries; WAL lets the daemon write while the dashboard reads. See §5. |
| Config | **TOML** (`tomllib` to read, `tomli-w` to write) | Human-editable, and the Settings tab can write it back. |
| Notifications | **Own alert cards** in the menu bar app (`cards.py`: non-activating floating `NSPanel`s, top right, until dismissed); **`osascript display notification`** for `--headless` and when cards are turned off | osascript banners appear under "Script Editor" and vanish after ~5 s; the persistent "Alerts" style can't be requested without a signed app bundle, and the user couldn't read alerts in time. Cards are drawn on the AppKit main thread (`AppHelper.callAfter` from the monitor thread) and fall back to a banner on any error. |
| Environment | **uv**-managed `.venv` inside the project | Nothing installed globally; `install.sh` runs `uv sync`. |
| Platform | **macOS only** | Uses launchd, AppKit, osascript, macOS sysctls. `install.sh` refuses other systems. |

Dependencies: Python ≥ 3.11 (uv chose 3.14), `psutil`, `rumps` (+ `pyobjc-core`,
`pyobjc-framework-Cocoa`), `textual` (+ `rich`), `textual-plotext` (+ `plotext`), `tomli-w`;
dev: `pytest`, `pytest-asyncio`. No database server, Docker, Node, root or Homebrew packages.

## 3. Source layout

```
Formula/spike-log.rb    Homebrew formula (this repo is its tap)
AGENTS.md               instructions for AI agents: rules, and where each kind of detail lives
docs/PRINCIPLES.md      the rules that don't change (P1-P9)
docs/ARCHITECTURE.md    this file: how spike-log is built
docs/DECISIONS.md       numbered decisions (D-001...): the reasons the code doesn't carry as comments
docs/guides/            usage, development and releasing, in detail
.claude/skills/         general working rules as skills (PR format, no comments, changelog, ...)
CHANGELOG.md            changes per version (Keep a Changelog); Unreleased until a release
scripts/bump-version.sh choose a minor/major version in a pull request (else CI bumps the patch)
scripts/version.py      the version: plan after a merge, bump (changelog, pyproject, uv.lock), formula tag
scripts/setup-release-bot.sh  one-time: CI's deploy key, its ruleset bypass, the `release` label
scripts/changelog.py    moves Unreleased into the version's section; prints a version's notes
scripts/lint.sh         ruff and the comment check, as CI runs them
scripts/check_comments.py  fails on comments and multi-line docstrings outside the allowed forms (D-001)
spike-log               bash launcher (follows symlinks, runs .venv/bin/python -m spike_log)
install.sh              uv sync, link ~/.local/bin/spike-log, create config, install LaunchAgent (--no-agent to skip)
uninstall.sh            remove agent and link; --purge also deletes config, history, logs
src/spike_log/
  cli.py                subcommands: tui (default), start, stop, daemon [--headless] [--log-file],
                        install-agent, uninstall-agent, status, config, cleanup
  paths.py              file locations; each overridable by env var (used by tests)
  config.py             dataclasses + defaults, TOML load/save, mtime-based Watcher
  collector.py          Snapshot of CPU / memory / disks / per-app usage
  apps.py               process → app name (outermost .app bundle)
  mempressure.py        memory pressure level via sysctl
  alerts.py             rule evaluation: sustain, cooldown, pause, spike events (pure logic)
  notify.py             osascript notification (banners)
  cards.py              alert cards that stay on screen until dismissed
  store.py              SQLite schema, writes, queries, prune, cleanup
  daemon.py             Monitor (everything but UI), menu bar app, headless loop, priority, signals
  guard.py              limits on spike-log itself: slow down, stop, watchdog, stop history
  control.py            start / stop / status of the menu bar app, start-at-login on/off
  selfusage.py          CPU/memory of one process over a sliding window
  proccontrol.py        Quit / Force Quit an app on request: process lookup, protections, signals
  tui/app.py            Textual App, tabs, key bindings, opens the app-history screen
  tui/live.py           Live tab
  tui/history.py        History tab (chart, Details, Spikes, rankings, spike-log itself)
  tui/app_history.py    one app's history (full screen)
  tui/alerts_view.py    Alerts tab (alerts and quits)
  tui/quit_dialog.py    confirm-then-quit dialog (key k)
  tui/settings.py       Settings tab
  tui/menubar.py        Menu bar tab (purpose, status, controls, spike-log's own usage)
tests/                  pytest suite (unit + Textual pilot tests); never touches real config/history
```

## 3a. Distribution

Two ways to install, which should not be mixed (each puts its own `spike-log` on PATH):

| Method | For | How |
|---|---|---|
| **Homebrew** | Normal use | `brew tap huulam29/spike-log https://github.com/huulam29/spike-log`, `brew install spike-log` |
| **git checkout + `install.sh`** | Development | uv venv in the project, `~/.local/bin/spike-log` symlink |

Homebrew decisions (asked and confirmed):
- **The formula lives in this repository** (`Formula/spike-log.rb`), so this repo is also the tap; no
  separate `homebrew-tap` repository to maintain.
- **Every merge gets a version; releases are asked for.** Decided with the user: a merge that doesn't
  change the version gets the next patch version automatically; a pull request that wants a minor or
  major version sets it itself (`scripts/bump-version.sh minor`) and is not bumped again. Releasing
  (tag, GitHub release, formula) happens only for a pull request labelled `release`, or when the CI
  workflow is run by hand with "release" ticked, so most merges don't ship.
- **How CI does it** (`.github/workflows/ci.yml`, all after the checks pass, on main only):
  - `version`: looks at everything merged since the bot's last commit (commits carrying the trailer
    `Release-Bot: yes`). If the version is unchanged since then, `scripts/version.py bump` takes the next
    patch version; if a pull request changed it, it is kept (its Unreleased entries are moved if it
    skipped that). Commits `Version X.Y.Z [skip ci]` to main. Also decides whether to release: any
    merged pull request in that range labelled `release`, or the run's `release` input.
    Concurrency group `main-version` runs one at a time; a waiting run that GitHub cancels loses
    nothing, because the next one covers its merges. If main moves during the push, it leaves the bump
    to the newer run.
  - `formula` (the Homebrew check): runs here only when releasing, on an Apple Silicon runner.
  - `release`: once the Homebrew check passed, and if the version on main has no tag, creates the annotated tag (notes = changelog section,
    `--cleanup=whitespace` so `###` headings survive), the GitHub release, and the bot commit pointing
    the formula at the tag.
  - `released`: on a fresh Apple Silicon runner, `brew tap` + `brew install spike-log` from the repository
    and checks `spike-log --version`.
- **The formula installs a git tag** (`url "….git", tag: "vX.Y.Z"`), the last *released* version, not
  the version on main. It needs no sha256: the checksum of GitHub's archive can't be known before the
  tag exists (the archive embeds the commit id), and a tag needs none. A test checks the formula names a
  version that exists in the changelog and isn't newer than `pyproject.toml`.
- **Writing to main from CI.** The repository's ruleset ("Main", all branches) blocks branch updates
  and creation for everyone but admins and the owner, and requires reviewed pull requests; CI's
  `GITHUB_TOKEN` can't bypass it. CI therefore pushes with a deploy key (secret `RELEASE_DEPLOY_KEY`),
  and the ruleset lists deploy keys as a bypass actor. `scripts/setup-release-bot.sh` sets this up (and
  rotates the key when re-run). The bot's commits only touch the changelog, `pyproject.toml`, `uv.lock`
  and the formula's tag line. Tags are not covered by the ruleset.
- **The repository is to be public** so Homebrew can download the archive without credentials.
  (Keeping it private and cloning via git with the keychain login was the alternative.) The visibility
  change is made by the owner on GitHub, not by tooling.
- **Start at login stays with spike-log**, not `brew services`: one mechanism (the Menu bar tab /
  `spike-log install-agent`), no competing launchd jobs. Homebrew prints caveats on how to start it,
  restart after upgrades, and remove the login item before uninstalling.

How the formula builds: it copies the source to `libexec`, then runs `uv sync --frozen --no-dev
--no-editable` with Homebrew's `python@3.14` (`UV_PYTHON_DOWNLOADS=never`), so dependencies come from
the pinned `uv.lock` as binary wheels. uv is a build-only dependency. `bin/spike-log` is a wrapper that
sets **`SPIKE_LOG_LAUNCHER`** to the stable `/opt/homebrew/opt/spike-log/bin/spike-log`; spike-log uses that
path (via `paths.launcher()`) in the LaunchAgent plist, for detached starts and for "Open dashboard",
so the login item keeps working after `brew upgrade` changes the versioned Cellar folder. A git
checkout has no `SPIKE_LOG_LAUNCHER` and uses the project's own launcher.

`spike-log --version` reads the installed package version; the formula's test checks it.

**Changelog.** `CHANGELOG.md` follows Keep a Changelog, newest version first. Every pull request adds
its changes under Unreleased; the `version` job (or `scripts/bump-version.sh`) moves them into a dated
version section and updates the compare links (`scripts/changelog.py`). Unreleased versions keep their
sections; a release uses its version's section as the tag's message and the GitHub release's notes.

**Lint.** Ruff, with its rules in `pyproject.toml` (`[tool.ruff]`), pinned in `uv.lock` like the other dev
tools, so a developer's `uv run ruff check` and CI's agree. It runs in its own Linux job: it needs nothing
from macOS, finishes in seconds, and installs only the dev group (the app's dependencies are macOS-only).
The selected families catch bugs (pyflakes, bugbear, pylint errors and warnings, asyncio), security
problems (bandit), outdated syntax for Python 3.11 and import order. Rules that fight the code's deliberate
style are left out: imports inside functions (they keep start-up light), complexity scores and literal
numbers in tests. A deliberate exception is a bare `# noqa: CODE` on its line, explained in D-002.
Formatting is not enforced.

**No comments in code.** Code explains itself through names, small functions and tests; the reasons
behind it are numbered in DECISIONS.md, which the code cites as `# D-014` where a line would otherwise look
wrong (D-001). Comments drift from the code they describe and are read one at a time; a decision log is
read as a whole and kept current with the change that makes the decision. `scripts/check_comments.py`
enforces the rule for Python (comment tokens, and docstrings longer than one line), shell, the workflows,
the formula and `pyproject.toml`, allowing only tool pragmas, a shebang and such short references. It
runs in the lint job (with a GitHub annotation on each offending line), in `scripts/lint.sh`, and as a
test.

**CI runners.** The tests run on Intel (`macos-15-intel`) on every pull request: GitHub's arm64 macOS
runners were short of capacity, and jobs waiting for one were cancelled after 15 minutes ("not acquired
by Runner"); Intel runners start within seconds, and the tests need only uv and Python. Apple Silicon,
the platform spike-log is built for, is tested by `apple-silicon.yml` every Monday and on demand, outside
the checks a merge waits for. The Homebrew jobs are the exception and run on Apple Silicon (`macos-15`):
Homebrew stopped providing bottles for Intel macOS in September 2026, so on Intel `brew install` compiles
spike-log's dependencies (python, uv, and through them rust and llvm) from source, 30 minutes or more; on
Apple Silicon it pours bottles in about 1.5 minutes. GitHub drops Intel macOS runners in 2027, when the
tests move to Apple Silicon too.
Pull request runs are cancelled by a newer push; runs on main never are, since one may be releasing.

**When the Homebrew job runs.** It installs spike-log the way users get it (Homebrew's Python, `uv sync
--frozen --no-dev`, the `bin/spike-log` wrapper) and runs the installed collector. That only breaks through
packaging: the formula, `pyproject.toml`, `uv.lock`, the `spike-log` launcher, `paths.py` (the launcher
path), the CLI entry points and the version scripts; ordinary code changes are covered by the tests. So on
pull requests it runs only when one of those files changed (job `changes`). On main it runs only before a
release: `version` decides to release, the Homebrew check runs on that commit, and `release` tags only if it
passed, since a release is what users install. Plain merges don't run it, so getting a version never waits
for it. It also runs weekly (Mondays), because Homebrew or a runner image can break the install with no
commit here, and when the workflow is run by hand. Running it rarely matters because it needs an Apple
Silicon runner, whose queue can stall for 15 minutes or more (see "CI runners"); when that happens on a
pull request, the other checks still report, and merging doesn't wait for it (the repository's rules
require a review, not checks).

## 4. The background process

### 4.1 One process for collector, alerts and menu bar
Decision: the collector, the alert engine, the history writer and the menu bar item are **one
process** (`Monitor` + a rumps `App`). History and alerts must keep working while the dashboard is
closed, and one process means one sampling pass feeds all three. `spike-log daemon --headless` runs the
same `Monitor` without the menu bar (for testing or SSH sessions).

**Threads.** `Monitor.run()` does all sampling, alert evaluation and database work on one worker
thread; the AppKit main thread only redraws the title and fills the dropdown from `Monitor.latest`.
Before, everything ran on the main thread, so a slow `ps`, a busy database (a WAL checkpoint waits up
to 5 s for a dashboard that is mid-query) or a stuck volume froze the menu bar. SIGTERM is delivered
through the run loop (PyObjC `MachSignals`): a plain Python handler would only run at the next timer.

A lock file (`daemon.lock`, `fcntl.flock`) guarantees a single instance. A second instance exits with
status 0, so launchd does not keep restarting it. The lock is retried for ~3 s first: `spike-log
status` and the dashboard probe it by taking it for an instant, and a daemon starting at that moment
must not mistake the probe for another copy.

### 4.2 Running it: launchd, optional
- **Start at login is optional.** Originally `spike-log` auto-started the menu bar app; the user decided
  it should not always run, so starting is an explicit choice: the dashboard's **Menu bar** tab (Start,
  Stop, "Start automatically when I log in"), or `spike-log start | stop | install-agent | uninstall-agent`.
- LaunchAgent `com.spike-log.agent`: `RunAtLoad`, `KeepAlive = {SuccessfulExit: false}` (restart after a
  crash, but **not** after "Quit spike-log" or Stop, which exit cleanly), `LimitLoadToSessionType = Aqua`
  (needs the GUI session for the menu bar), `ThrottleInterval = 30` (if it keeps failing at start-up,
  it is retried every 30 s, not 10), logs to `~/Library/Logs/spike-log/`.
- Stop sends SIGTERM to the PID in the lock file; the daemon closes open spikes and exits 0.
- Turning start-at-login on while a manually started copy runs hands it over to launchd (stop, then
  bootstrap) so there is only ever one copy. Turning it off keeps the app running for the session.

### 4.3 Sampling
| Setting | Default | Notes |
|---|---|---|
| Live sample | every **5 s** | Menu bar title and alert evaluation |
| History row | every **30 s** | ~20k rows per 7 days |
| Retention | **7 days** | Pruned hourly, cleaned daily |

A history row is the **aggregate of the live samples in its window**, not a single sample: average
system CPU, peak memory/swap/pressure, per-app average CPU and peak memory. A burst between two
history rows is therefore not lost.

### 4.4 Per-app attribution
- Processes are grouped into the **outermost `.app` bundle** in their executable path, so all Chrome
  helpers count as "Google Chrome". Other processes keep their process name.
- spike-log's own processes (`python -m spike_log …`) are labelled **"spike-log"**, not "python", so its own
  share is visible like any other app's.
- Per-app CPU is % of one core summed over the app's processes and can exceed 100%. System CPU is 0–100%.
- **System processes are included.** A normal user can't read other users' processes (WindowServer,
  kernel_task, mds_stores, backupd, softwareupdated...: ~40% of all processes on the development Mac,
  and at times over half of the CPU in use). They are read through `/bin/ps`, which macOS installs
  setuid root for this purpose (Stats does the same); one run per sample, ~10-15 ms of CPU.
  `sampling.system_processes = false` turns it off.
- **Short-lived processes.** CPU % comes from CPU-time deltas between samples. A process first seen at
  this sample but started after the previous one gets all its CPU time counted (it was all spent in this
  interval); before, its first sample counted 0, so build steps and other short jobs vanished.
- **The rest is shown, not hidden.** System CPU minus the sum over processes (kernel work, processes
  that started and ended between samples) appears as a pseudo-app **(kernel & short-lived)**; per-app
  alert rules ignore it. Without it, a spike caused by the kernel or a build was attributed to
  whichever visible app was busiest.
- **Memory is the physical footprint** (`proc_pid_rusage`, `ri_phys_footprint`), as in Activity
  Monitor and `top`. Summed RSS was wrong in both directions: it counts shared pages once per process,
  and it drops compressed and swapped pages, so under memory pressure a 5 GB WebKit process read as
  317 MB. Processes read through `ps` have RSS only.
- System CPU % is computed from `psutil.cpu_times()` deltas kept by the collector, not with
  `psutil.cpu_percent()`, whose baseline is per thread.

### 4.5 Alerts
- Rule = value past a threshold **sustained for N seconds**, then a per-rule **cooldown** (default 10 min)
  before the same rule/scope alerts again. Chosen over immediate alerts to avoid noise from short bursts.
- Default rules (all editable in Settings / config.toml):

| Rule | Default |
|---|---|
| CPU total | > 85% for 30 s |
| Memory used | > 90% for 30 s, **or** macOS memory pressure "critical" |
| Disk free (per volume) | < 10%, immediate, 1 h cooldown |
| One app's CPU | > 80% for 2 min |
| One app's memory | > 4 GB for 30 s |

- **Disk free** is the space Finder reports as available (`NSURLVolumeAvailableCapacityForImportantUsageKey`,
  which includes purgeable space), refreshed once a minute. psutil's percentage for `/` is the sealed
  system volume's own usage (~13 GB) against the container's free space, so a 93%-full disk read as 70%
  free and the alert could only fire with ~1.4 GB left. Network shares are skipped.
- **A spike ends** only after the value stays below the threshold for 10 s (`CLEAR_AFTER`), and ends at
  the first sample below it; one dip no longer splits an episode into several spikes and alerts.
- **Sleep:** a gap of more than 3 sample intervals (at least 60 s) between samples ends open spikes at
  the last sample before it, and starts a fresh history window, so nothing stretches over a night.
- **Delivery comes first:** the notification is sent before anything is written; a failed database
  write is logged and retried (a spike's row is written at its next update), never at the cost of an alert.
- **Pause alerts** (1 hour / until resumed) from the menu suppresses notifications only.
- The engine (`alerts.Engine`) is pure: snapshot in, alerts and spike events out. It is unit-tested
  with a fake clock.

### 4.6 Spikes
A spike is a **sustained breach of any rule**. It opens when the rule's duration is met (starting at the
first breaching sample), records the **apps on top at its peak** (updated whenever a new peak is
reached), and closes when the value drops back. Spikes are recorded even while alerts are paused or
notifications are off: history should be complete regardless of whether anyone was notified. Spikes
left open by a crash are closed when the store is next opened; SIGTERM closes them cleanly.

### 4.7 Menu bar
Title `C 23% M 61%`. Dropdown: memory and swap, free space per volume, top 3 apps by CPU, recent alerts,
Pause alerts, Open dashboard (runs `spike-log tui` in Terminal), Edit config file, spike-log's own usage,
Quit.

### 4.8 Config reload
The daemon checks `config.toml`'s mtime every tick and reloads on change, so Settings saved in the
dashboard apply within one sample, with no restart. A malformed file falls back to defaults (logged);
unknown keys and wrongly typed values are ignored individually, and so are numbers outside their
range (`config.LIMITS`: e.g. a 0 s sample interval, which NSTimer would turn into a 0.1 ms busy loop,
0 days of retention, which would delete all history, NaN thresholds, fractions where a count is
needed). Each is logged and the default used. The Settings tab checks the same ranges before saving,
and reloads its fields when the file was edited by hand.

## 5. Data model (SQLite)

File: `~/Library/Application Support/spike-log/history.db`, WAL mode. The daemon is the main writer; the
dashboard opens it read-only (`mode=ro`) and writes only one row per Quit / Force Quit, through a
short separate connection (`record_process_action`).

| Table | One row per | Contents |
|---|---|---|
| `samples` | history tick | ts, cpu, mem_pct, mem_used, swap_used, pressure |
| `disk_samples` | tick × volume | ts, mount, label, pct_used, free_bytes |
| `app_samples` | tick × top app | ts, app, cpu, rss, kind (`cpu` / `mem`): top 5 by CPU and top 5 by memory |
| `app_usage` | tick × active app | ts, app, cpu, rss: every app ≥ 0.5% CPU **or** ≥ 50 MB, plus the top lists |
| `spikes` | spike | rule, scope, start_ts, end_ts, peak, top_apps (JSON) |
| `alerts` | notification sent | ts, rule, scope, value, threshold, message |
| `self_samples` | tick | spike-log's own cpu/rss, and all spike-log processes together (total_cpu/total_rss) |
| `process_actions` | Quit / Force Quit from the dashboard | ts, app, action (`quit` / `force quit`), pids (JSON), result |
| `meta` | key | e.g. `last_cleanup` |

Decisions:
- **SQLite over JSON Lines / CSV** (asked and confirmed): indexed range queries ("top apps between 14:00
  and 14:30 yesterday"), safe concurrent reader/writer, cheap retention by `DELETE`.
- **Top lists always, plus active apps** (asked and confirmed). Initially only the top 5 by CPU and memory
  were stored. To show any app's history, every *active* app is recorded too: about 10 apps per row on
  the development Mac, ≈ 9 MB per week. Recording every app (~290 per row, ≈ 250 MB per week) was
  rejected. Below both limits an app reads as idle (0); the UI says that this also covers "not running".
  Both limits are configurable (`sampling.app_min_cpu`, `sampling.app_min_mem_mb`).
- **Schema version** in `PRAGMA user_version` (now 2: `process_actions` added); a change to existing tables bumps it and adds a
  step to `Store._migrate()`.
- **Damaged database:** the daemon runs `PRAGMA quick_check` when it opens the file; if the file is
  damaged it is renamed `history.db.damaged-<time>` and a new one started (logged), instead of a crash
  that launchd would restart forever. Locked or full disks are not treated as damage.
- **When the database fails while running** (D-048): no server or connection pool is involved (one
  connection in the daemon, one read-only per dashboard), so the failures are the file's own.
  | Failure | What the daemon does |
  |---|---|
  | Disk full, locked | Alerts still show; the failure is logged once, retried quietly, and its end logged |
  | File deleted or moved | Noticed at the next sample; a new file is started and open spikes move to it |
  | File damaged | After 3 failed writes it is moved aside as `history.db.damaged-<time>`, a new one started |
  | Cannot open at start-up | Runs without history and tries again every 30 s |
- **Only the daemon ends leftover spikes** (`Store(owner=True)`), at the last record before it stopped.
  Other writers (`spike-log cleanup`) no longer close the running daemon's live spikes.
- **Schema evolves by `CREATE … IF NOT EXISTS`**; queries on newer tables tolerate older databases
  (return empty) so a dashboard can open a file written by an older daemon.
- **Maintenance:** hourly prune of rows older than the retention period; **daily cleanup** in the
  daemon (prune, `VACUUM`, `wal_checkpoint(TRUNCATE)`), also at start-up when a day has passed since
  the last one, and on demand with `spike-log cleanup`. Chosen over a separate scheduled job: nothing is
  written while the daemon is stopped, so there is nothing to clean then. If an open dashboard blocks
  `VACUUM`, rows are still deleted and compaction is retried the next day.

## 6. The dashboard

Tabs (keys `1`–`5`, `q` quits):

| Tab | Shows | Data source |
|---|---|---|
| **Live** | CPU/memory gauges and 5-minute sparklines, disks, all apps sortable by CPU/memory (`s`), one row per app and owner, root's apps hidden or shown with `r` | Its own `Collector`, every 2 s |
| **History** | Range 1h/24h/7d; CPU+memory chart with a time cursor (←/→, shift ×10); **Details** panel (top right) with the top apps at the cursor or the selected spike; full-width tabs: Spikes, App ranking (CPU), App ranking (memory), spike-log itself | SQLite |
| **Alerts** | Every notification in the last 7 days, and every Quit / Force Quit you made ("You: quit") | SQLite |
| **Settings** | All rules (enabled, threshold, duration, cooldown), notifications, pressure alert, intervals, retention, top N, app-history limits; validated before saving | config.toml |
| **Menu bar** | What the menu bar app does, what is lost when it is not running, live status, Start/Stop, start-at-login switch, spike-log's own resource use (live and last 7 days) | control.py, psutil, SQLite |

**App history screen:** Enter on an app in the Live table, a History ranking, or a per-app spike opens
that app's history: range 1h / 6h / 24h / 3d / 7d, CPU and memory chart, averages and peaks with times,
share of time active, and every spike it caused or was among the top apps for. Esc goes back; tab keys
close it and switch tab.

### 6.1 Quitting apps

**Kill-it** (`k` on the Live table; `k` or the **Kill-it** button on the app history screen that
Enter opens) opens a dialog. The button takes no keyboard focus, so a stray Enter cannot open it. Decisions (asked and discussed):
- **Only on request, never automatic.** Killing on a threshold was rejected: high usage is often wanted
  work (builds, exports, indexing), and ending it loses data. spike-log observes; you decide.
- **Confirm first, Cancel focused.** The dialog lists the processes it would end (pid and command).
- **Graceful first.** An app bundle's main process (`Foo.app/Contents/MacOS/…`) is asked to quit through
  `NSRunningApplication.terminate()`, as ⌘Q: the app may ask to save, and closes its own helpers. Other
  processes get SIGTERM. After 5 s, anything still running is offered **Force Quit** (SIGKILL), again
  with Cancel focused and a warning that unsaved work is lost.
- **Whole app, not single helpers.** The dialog acts on the app as spike-log groups it; killing one
  helper only crashes a tab or renderer.
- **Own processes only; no admin rights.** Other users' (system) processes are left alone, and an app
  made only of them is refused.
- **Protected:** loginwindow, WindowServer, Dock, Finder, SystemUIServer, ControlCenter, launchd,
  kernel_task; spike-log itself; the "(kernel & short-lived)" row; and every app the dashboard runs inside
  (its terminal and shell), found from its parent processes.
- **No pid reuse accidents.** Each process is identified by pid and start time, checked again right
  before each signal; a pid that now belongs to another process is skipped.
- **Recorded** in `process_actions` and shown in the Alerts tab, so a later look at a spike shows that
  you quit the app at that time.

UI decisions made along the way:
- Charts plot **the peak per point** when downsampling (≤ 400 points), so spikes stay visible at 7 days.
- Chart x-axis labels are computed by spike-log, not by plotext's date parser, which ignored the local
  timezone (labels were 7 hours off).
- The Spikes table only moves the chart cursor when the user highlights a row (not when it refills).
- Details sits at the right of the range selector row (6 rows tall, scrolls), so the chart and the
  tables below get the full width (user request, from a mock-up).
- History hints point to the Menu bar tab when no recent records exist.

## 7. spike-log's own footprint

Requirement from the user: a monitor must not itself cause the spikes it reports (unlike Activity
Monitor). Measured on the development Mac (~500 processes); CPU is % of one core:

| Part | Before | After |
|---|---|---|
| Menu bar app, average | 0.50% | ~0.2–0.3% |
| Work per 5-s sample | 4.1 ms | 0.75 ms |
| Dashboard, Live tab | 1.3% | ~1.2% (only while visible) |
| Dashboard, other tabs | Live kept sampling | 0.1–0.3% |

How:
- **One syscall per process per sample.** `proc_pid_rusage` (via ctypes) returns CPU time and the
  memory footprint in one call; it is **verified at start-up against psutil** for its own PID (CPU
  times are in Mach units, 125/3 ns on Apple Silicon), with psutil's `proc_pidtaskinfo` as the fallback. CPU % is computed from cpu-time deltas; names (exe path, cmdline) are resolved only for new
  PIDs; PID reuse is detected by CPU time going backwards.
- **System processes** cost one `ps` run per sample (~10-15 ms of CPU, ~0.3% of one core at 5 s);
  free disk space is looked up once a minute (~9 ms per volume).
- **Menu bar:** the dropdown is filled only when opened (NSMenu delegate `menuWillOpen:`); the title is
  redrawn only when its text changes; the NSTimer has a tolerance so macOS can coalesce wake-ups.
- **Priority:** the agent is `ProcessType = Standard` (it was `Interactive`, which exempts a job from
  throttling), and the process sets **QoS "utility"** plus `nice 5`. Utility rather than background QoS,
  because background can make the menu lag exactly when the system is busy.
- **Dashboard:** each tab refreshes only while visible; the Live table updates cells in place instead
  of rebuilding (rebuilding forced a full layout each time); static text is re-rendered only when changed.

**Guarding it at run time** (D-047): the numbers above are also enforced while it runs.

| Over the limit | What spike-log does |
|---|---|
| Own CPU > 5% of one core over a minute | Samples 2×, then 4×, then 8× less often; back to normal after 10 calm minutes |
| Still > 5% at 8× less often | Stops itself |
| Memory footprint > 200 MB | Stops itself |
| Monitor or main thread silent for 5 min | Saves every thread's stack, stops itself |
| More than 5 alerts in a minute | Stores them all, shows the rest as one "More alerts" |

After a stop it starts again by itself (launchd, or a new copy when started by hand); after a third stop
within an hour it stays stopped and says so in a notification. Each tick also runs in an autorelease pool:
Foundation calls on the monitor thread used to leak ~1.3 MB a day.

**Tracking it over time** (so a future regression can be investigated):
- `self_samples` stores, every history row, the daemon's exact CPU over the interval (cpu-time delta,
  so all of its work counts) and its memory, plus all spike-log processes together. The first interval
  after start-up is skipped so start-up work does not appear as a spike at every login.
- Shown in **History › spike-log itself** (chart, average, peaks with times) and as a 7-day summary in the
  Menu bar tab, next to live readings. The menu bar dropdown shows the last minute.
- Any interval above **5% CPU** is logged as a warning in `~/Library/Logs/spike-log/spike-log.log`.
- Memory fluctuates between ~30 and ~70 MB because macOS compresses idle pages; it is not growth.

## 8. Logging

Per the user's global rule, routine activity is **not** logged at INFO: only start/stop, alerts, spike
start/end, config reloads, cleanups, warnings and errors. Per-tick detail (e.g. "history row written")
is DEBUG, enabled with `SPIKE_LOG_DEBUG=1`. The log rotates at 1 MB × 3.

## 9. Files on disk

| Path | Contents |
|---|---|
| `~/.config/spike-log/config.toml` | Settings |
| `~/Library/Application Support/spike-log/history.db` (+ `-wal`, `-shm`) | History |
| `~/Library/Application Support/spike-log/daemon.lock` | Single-instance lock, holds the daemon PID |
| `~/Library/Application Support/spike-log/guard.json` | The last 20 times spike-log stopped itself (D-047) |
| `~/Library/Logs/spike-log/` | `spike-log.log`, launchd `stdout.log` / `stderr.log`, `stall-threads.txt` after a stall |
| `~/Library/LaunchAgents/com.spike-log.agent.plist` | Only when start-at-login is on |
| `~/.local/bin/spike-log` | Symlink to the launcher |

## 10. Testing

`uv run pytest`. `tests/conftest.py` points config, data and log paths at a temporary directory, so
tests never touch real data. Coverage: app grouping, config round-trip and bad input, alert
sustain/cooldown/pause/per-app logic, store writes/queries/prune/cleanup and older-schema tolerance,
the fast process reader against psutil's public API, `ps` parsing and system processes being seen,
short-lived processes counted, disk free matching Finder, config ranges, spike hysteresis and sleep gaps,
damaged-database recovery, alerts surviving database errors, the lock against status probes,
the History cursor and tables keeping their place on refresh, spike-log process detection, the daemon recording
its own usage and the once-a-day cleanup, and Textual pilot tests for every tab, Settings validation,
the Menu bar tab (with control functions mocked, because they act on the real launchd job) and opening
an app's history with Enter.

Manual checks done during development: a headless daemon with low thresholds and a `yes` CPU hog
(alert and spike naming the culprit), SIGTERM closing spikes, the real LaunchAgent's start/stop and
start-at-login hand-over, CPU measurements with `psutil` and macOS `sample`, and screenshots of every
tab rendered from Textual.

## 11. Known limitations

- Quit was checked on a real app (TextEdit with a saved document: asked to quit, gone in 0.5 s). The
  save prompt for unsaved changes comes from the app itself and was not exercised by a test.
- Banners (headless, or cards turned off) show as coming from "Script Editor" (osascript). Alert
  cards ignore Focus / Do Not Disturb.
- `kernel_task` is not listed by `ps`; its CPU is part of **(kernel & short-lived)**. System processes
  read through `ps` report resident memory, not footprint.
- Processes that start and end between two samples are counted only in **(kernel & short-lived)**,
  not under their app.
- Apps below the recording limits read as idle; idle and not running are indistinguishable.
- Per-app history before the `app_usage` table existed only has top-5 data (gaps for quiet apps).
- The fast process reader calls `proc_pid_rusage` through ctypes; it is verified at start-up and falls
  back to psutil automatically if a macOS change makes it disagree.
- Seeing system processes relies on `/bin/ps` staying setuid root; if it ever stops, they drop back into
  **(kernel & short-lived)** (nothing breaks).
- The menu bar item has been verified by its code running without errors, not by a visual check.
- A full `brew install` has not been run end to end on the development Mac: Homebrew stopped because
  that Mac's Command Line Tools were outdated (it requires current ones to build any formula from
  source). The formula's steps were verified by hand: uv build from the lock with Python 3.14,
  wrapper, `SPIKE_LOG_LAUNCHER`, `--version`, and a daemon start/stop.
