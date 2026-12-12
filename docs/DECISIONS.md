# Decisions

Why spike-log's code is the way it is, one entry per decision. The code holds no explanatory comments
(D-001): when a line would surprise a reader, it carries a short reference such as `# D-014` to the entry
that explains it. [ARCHITECTURE.md](ARCHITECTURE.md) describes the design as a whole; this file keeps the
smaller decisions that would otherwise live in comments.

Adding one: take the next number, write what was decided and why, and reference it from the code if the
code would look wrong without it. Don't renumber or delete entries; mark a replaced one "Superseded by
D-0NN".

## Working on the code

### D-001: No comments in code; decisions live here
Code explains itself through names, small functions and tests. Reasons, trade-offs and history go in this
file or in ARCHITECTURE.md, where they can be read as a whole and kept current; comments drift from the
code they describe and were collecting essays.
- Allowed in code: tool pragmas (`# noqa: CODE`, `# type: ...`, `# pragma: ...`, `# fmt: ...`,
  `# shellcheck disable=...`), a shebang, and a short reference of at most 60 characters:
  `# D-014`, `# see D-014`, `# see ARCHITECTURE.md §4.5`, or an https link.
- Docstrings are one line: what the function, class or module is for. Detail that needs more belongs
  here.
- This applies to Python, shell scripts, the launcher, the GitHub workflows, the Homebrew formula and
  `pyproject.toml`. `scripts/check_comments.py` enforces it and runs with the lint, locally and in CI.
- Usage text a script prints is code (a string), not a comment.

### D-002: Lint rules
Ruff with these families: pyflakes, pycodestyle (120 columns), import order, bugbear, pyupgrade for
Python 3.11, comprehensions, simplifications, ruff's own checks, unnecessary code, performance, return
statements, naming, pytest style, asyncio, bandit and pylint's errors and warnings. Formatting is not
enforced (it would rewrite most files at once).
Ignored everywhere:
- PT018 (composite assertions): `assert a and b` reads fine in these tests.
- S603, S607 (subprocess): every call passes a fixed argument list to a system tool on PATH
  (osascript, launchctl, sysctl, ps); none goes through a shell.
- RUF001 (ambiguous unicode): the UI uses ×, – and ▼ on purpose.
- PERF401 (append in a loop): clearer than `extend()` for the multi-line records built in alerts and
  the Live tab; the lists are a few items long.
Ignored in some files:
- tests: S101 (assert is how pytest tests), S108 (fixed /tmp paths in fake data), S110 (cleanup).
- scripts: S101.
- `src/spike_log/tui`: RUF012, since `BINDINGS`, `CSS` and the like are Textual class attributes the
  framework reads and nothing mutates.
Line-level exceptions (`# noqa`) and their reasons:
- N802 on `openDashboard_` (cards.py) and `menuWillOpen_` (daemon.py): Objective-C selector names,
  which PyObjC derives from the method name.
- S608 in store.py: the table, column and ORDER BY names come from fixed lists in the code, never from
  input; values are always bound parameters.
- SIM115 on the daemon's lock file: see D-019.
- S101 in quit_dialog.py: the Go button is enabled only once a plan exists, so the assert states an
  invariant.
- S110 in collector.py: fallbacks; see D-006 and D-007.

## Measuring (collector, procinfo, apps)

### D-003: Memory is the physical footprint
An app's memory is the sum of its processes' physical footprint from `proc_pid_rusage`, the figure
Activity Monitor and `top` show: it includes compressed and swapped pages and doesn't count shared pages
twice the way summed RSS does. Other users' processes (WindowServer, Spotlight's mds_stores, Time
Machine's backupd) can't be read by a normal user, so they are read through `/bin/ps`, which macOS
installs setuid root for this purpose; ps gives RSS, not the footprint, and CPU time at 10 ms resolution,
so their figures are approximate. The `ps` run happens only with `system_processes` on. The rusage reader
is checked against psutil for spike-log's own process before it is trusted.

### D-004: CPU % per process from CPU-time deltas
CPU % is the change in a process's CPU time between two samples over the wall time between them, as a
percentage of one core, summed over an app's processes, so it can exceed 100. A process that started since
the previous sample spent all of its CPU time in this interval. If a pid's CPU time goes backwards, the pid
was reused by a new process and its baseline starts again. CPU times from `proc_pid_rusage` are in Mach
time units: nanoseconds on Intel, 125/3 ns on Apple Silicon.

### D-005: Unattributed CPU is shown as its own app
CPU the machine used that no listed process accounts for (the kernel, and processes that started and ended
between two samples, such as compiler runs during a build) is shown as the app "(kernel & short-lived)",
or "(system & short-lived)" when other users' processes aren't read. Without it a spike would be pinned on
whichever visible app happened to be busiest. These pseudo-apps never get per-app alerts.

### D-006: Disk space as Finder reports it
Free space is `NSURLVolumeAvailableCapacityForImportantUsageKey`, which includes purgeable space macOS
frees on demand, as Finder shows; without PyObjC, or when the volume vanished, `statvfs` (without
purgeable space). Space is refreshed every 60 s: it changes slowly and each lookup costs about 10 ms.
APFS volumes of one container share their space, so they are listed once. Network shares are skipped:
`statfs` on a share whose server has gone away can block for minutes.

### D-007: Fallback chain for reading a process
`proc_pid_rusage` first (D-003). If it is unusable, psutil's C call for `proc_pidtaskinfo`, used only if its
CPU time and RSS for spike-log's own process match the public psutil API (within 0.5 s and 64 MB);
otherwise the public API. Any error while probing a reader means "don't use it".

### D-008: System CPU % is computed by spike-log
Whole-machine CPU % comes from the change in `psutil.cpu_times()` since the previous sample, not from
`psutil.cpu_percent()`, whose baseline is per thread and shared by every caller in the process. The kernel
updates these counters about once a second, so two samples closer than that can show no change; the
first sample only sets the baseline.

### D-009: Processes are grouped by their outermost app bundle
A process inside a `.app` bundle counts towards the outermost bundle, so "Google Chrome Helper (Renderer)"
is "Google Chrome". Anything else keeps its process name.

## Alerts and spikes

### D-010: A spike survives a short dip
A spike ends only after the value has stayed below its threshold for `CLEAR_AFTER_SECONDS` (10), and then
ends at the first sample below. One episode with a dip in the middle is one spike and one alert, not
several. An app that quits closes its spike the same way.

### D-011: Sleep ends spikes and history rows
A gap of `GAP_INTERVALS` (3) sample intervals, and at least `MIN_GAP_SECONDS` (60), between two evaluations means
the Mac slept or the process was stopped. Open spikes end at the last sample before the gap instead of
stretching across it, and a new spike needs its own sustained breach. The history writer likewise doesn't
fold samples from before the sleep into a row stamped after it.

### D-012: Cooldown survives a dip; idle state is dropped
After an alert, the same rule and scope stay quiet for the cooldown even if the value dips and comes back.
Per-app state for apps that are no longer above anything is dropped so memory stays bounded. A paused rule
is paused until `inf`, i.e. until resumed.

### D-013: The alert engine is pure logic
`Engine.evaluate()` takes a snapshot and returns what happened (alerts, spike events). The daemon turns
that into notifications and database rows, so the rules are tested without I/O.

## The background process (daemon, control, cards, notify)

### D-014: A delivered alert beats a stored one
The daemon notifies first and writes afterwards: a database problem (disk full, locked) must never cost the
user an alert. A spike whose "open" row failed to write is retried on each later event while the spike
is open, and dropped when it closes; history writes resume once storage recovers.

### D-015: The main thread only draws
Sampling, alert evaluation and database work run on the monitor thread, so a slow disk, a busy database or a
slow `ps` never freezes the menu bar. The main thread redraws the title from the latest sample (only when
the text changed: redrawing a status item costs more than comparing strings) and fills the dropdown only
when it opens (`menuWillOpen_`). Its timer has a tolerance so macOS can batch wake-ups (a redraw may be up
to a second late). The menu delegate is kept in a Python attribute because NSMenu holds it weakly.
Notifications run `osascript` without waiting for it.

### D-016: spike-log runs as low-importance work
QoS "utility" makes macOS prefer efficiency cores and yield to user-facing apps while the menu stays
responsive; pure "background" QoS made the menu lag when the system was busy. Threads started afterwards
inherit it. The process also runs at `nice` 5 and the LaunchAgent uses `ProcessType` Standard, not
Interactive, so macOS may throttle it under load.

### D-017: spike-log measures itself honestly
Its own usage is recorded as a CPU-time delta per history row, so everything it did counts (sampling,
alerts, database, menu bar), both for the menu bar process alone and for all spike-log processes including an
open dashboard. The first interval holds start-up work and is not recorded; the sliding window reports
nothing until 10 s are covered. A row above `OWN_CPU_WARNING_PERCENT` (5 %, against a normal 0.3 %) also
leaves a warning in the log.

### D-018: Signals go through the run loop
SIGTERM (from launchd and `spike-log stop`) is delivered with `PyObjCTools.MachSignals`, through the AppKit
run loop, at once. A plain Python signal handler only runs when the run loop next calls into Python, i.e.
at the next timer.

### D-019: One daemon at a time
The daemon holds an exclusive `flock` on `daemon.lock` for its whole life, so the file is opened without
`with` and never closed by the code. It is opened in append mode so a second daemon doesn't truncate the
file the first one holds. Taking the lock is retried briefly: `spike-log status` and the dashboard probe it by
taking it for an instant, and a daemon starting at that moment must not conclude it is a second copy.

### D-020: The running version is written down
The daemon writes its version to `daemon.version`. After an upgrade the old version keeps running until
restarted; the dashboard and `spike-log status` compare the two. A daemon without the file was started by a
version before 0.2.0.

### D-021: Stopping closes spikes
On a clean stop the daemon closes its open spikes, so the history shows when monitoring stopped.

### D-022: The LaunchAgent restarts only after a crash
`KeepAlive` with `SuccessfulExit: false`: launchd restarts the daemon after a crash but not after "Quit
spike-log" or `spike-log stop`, which exit cleanly. `ThrottleInterval` 30 retries a failing start every 30 s
instead of launchd's 10 s. `spike-log start` with start-at-login on hands a running copy over to launchd so
there is only one; unloading ignores "not loaded".

### D-023: Alert cards instead of banners
`osascript` notifications appear as banners from "Script Editor" that vanish after about five seconds, and
an unsigned script can't ask for the persistent "Alerts" style. So the menu bar app draws its own cards:
non-activating panels (they don't take focus) at the top right of the screen with the menu bar, newest on
top, above normal windows and below menus and system UI, in the popover material so they follow light and
dark mode, always drawn active. The text is selectable so it can be copied. Dismiss and an × at the top right (like the close button
macOS banners have) both close the card; Open dashboard closes it and opens the dashboard. A repeat of the same rule and
scope updates its card. Beyond `MAX_CARDS` (4) the oldest card closes; it stays in the menu's Recent alerts.
Cards run on the main thread; the monitor thread hands alerts over with `callAfter`. With cards on, the
banner is not sent.

## Storage (store)

### D-024: Schema versions and older databases
`PRAGMA user_version` is the schema version; a change to the tables bumps it with a step in `_migrate()`.
Version 1 is the original tables, version 2 added `process_actions`; neither needed data converted. The
dashboard, which may run against a database an older daemon wrote, treats a missing table as empty. It also
creates `process_actions` itself when recording a Quit, because it may do so before the daemon has upgraded
the database; that write uses a short separate connection, since the dashboard's own is read-only, and WAL
lets it run alongside the daemon.

### D-025: Only the daemon repairs
Only the owning store (the daemon) closes spikes left open by a previous run, ending them at the last record
before it stopped; another writer such as `spike-log cleanup` must not end the daemon's live spikes. Only the
daemon, with `recover`, moves a damaged database aside and starts a new one. Locked, disk full and
permission errors are not damage: the history is kept. A store that can't open read-only creates the
schema so the viewer has tables to read.

### D-026: Durability and maintenance
`synchronous=NORMAL` is safe with WAL and costs one fsync per checkpoint. Daily maintenance deletes expired
rows, compacts the file and truncates the write-ahead log; `VACUUM` can fail while a dashboard holds a read
lock, in which case the rows are still deleted and compaction is retried next time.

### D-027: What per-app history holds
Each history tick stores every app at or above either recording limit, plus the top lists so those are
always complete. An app's series has a zero at every tick where it wasn't recorded (idle or not running).

## Configuration

### D-028: A bad value never stops the daemon
Every number has an accepted range and type in `config.LIMITS`. A value outside it (or NaN, or a fraction
where a whole number is needed) is ignored with a log line and the default kept, because the daemon
reloads the file as soon as it is saved. Unknown keys and wrong types are ignored the same way. The
Settings tab stores whole numbers as integers, and reads the file again before saving so it doesn't write
stale values over a hand edit made meanwhile.

## The dashboard (tui)

### D-029: Views work only while visible
A view refreshes only while it is shown and catches up at once when shown again; the Menu bar tab calls
launchctl and psutil only while visible, and its 7-day summary refreshes less often. Sampling about 500
processes is the dashboard's main cost.

### D-030: Tables keep the reader's place
`refill()` replaces a table's rows only when they changed, keeps the row under the cursor selected by key
wherever it moves, and restores the scroll position after the next layout, so a refresh never jumps the
list. The Live tab's app table is a set of fixed slots (1st, 2nd, ... busiest) updated in place, cell by
cell: clearing and refilling it made Textual redo its layout each time, most of the dashboard's CPU use.
The cursor follows the selected app when the ranking changes. Highlight events caused by a refill are
ignored; only the user's moves count.

### D-031: Renaming a column header
Textual has no public call to change a column's label, so `set_column_label` replaces it on the column and
clears the table's render caches. Columns are created with the sort mark already in the label so each is
wide enough for it.

### D-032: The history chart
The chart uses numeric x values with spike-log's own tick labels, because plotext's date parsing ignores
the local time zone. Points are bucket maxima so spikes stay visible, and a point carries the timestamp of
its bucket's highest CPU row so "apps at this point" shows the apps of the peak that is drawn. The cursor is
a moment in time, not a row position, so new rows arriving don't move it.

### D-033: Kill-it can't be triggered by accident
The app history screen's Kill-it button can't take focus: a stray Enter must not open the quit dialog. Click
it or press `k`.

### D-034: The quit dialog
Steps: look up the app's processes, confirm Quit (Cancel focused), ask the app to quit and wait `GRACE_SECONDS` (5), and if anything is still running offer Force Quit (Cancel focused again). Every Quit and Force
Quit is recorded and shows in the Alerts tab; a failed write is reported without hiding that the action
happened. See ARCHITECTURE.md §6.1 for the safety rules.

## Packaging and CI

### D-035: Paths and the launcher
`SPIKE_LOG_LAUNCHER`, set by Homebrew's wrapper to its stable opt path, is the command launchd and "Open
dashboard" run, so the LaunchAgent survives `brew upgrade` moving the versioned Cellar folder. A git
checkout uses the `spike-log` launcher script, which resolves symlinks (such as `~/.local/bin/spike-log`) to find
the project. A source tree that was never installed reports version `0+unknown`.

### D-036: The Homebrew formula
The formula installs a git tag (no checksum to update) and builds its virtual environment with `uv sync
--frozen` from `uv.lock`, using Homebrew's Python and never downloading one. Only the release job changes
its tag. See ARCHITECTURE.md §3a.

### D-037: CI runners
Tests run on Intel macOS (`macos-15-intel`): GitHub's Apple Silicon runners were often short of capacity and
jobs waiting for one were cancelled. The Homebrew jobs run on Apple Silicon (`macos-15`): Homebrew no longer
provides bottles for Intel macOS, so an install there compiles Python, uv, Rust and LLVM. The test suite
runs on Apple Silicon weekly in `apple-silicon.yml`, which covers what differs there (such as Mach time
units) without blocking merges. Images are pinned, since `macos-latest` moves. Lint, shellcheck and the
dependency audit run on Linux; the audit reads the fully pinned, hashed export and installs nothing, so the
macOS-only packages don't matter.

### D-038: When CI jobs run and wait
Pull request runs are cancelled by a newer push; runs on main never are, since one may be releasing. The
Homebrew check runs on pull requests that change packaging files, before every release, weekly and by hand,
never for a plain merge (ARCHITECTURE.md §3a). `version` runs one at a time (group `main-version`); a waiting
run GitHub cancels loses nothing because the next covers every merge since the bot's last commit. The
release job has no group, so a release can't be dropped that way.

### D-039: Release mechanics
CI writes to main with a deploy key the ruleset lets through (`scripts/setup-release-bot.sh`, which keeps
the private key only in a temporary folder and can be re-run to rotate it). The bot's commits carry the
trailer `Release-Bot: yes`, which marks where the next version's merges start. A release tag is annotated
with `--cleanup=whitespace` so the notes keep their `###` headings (git strips `#` lines by default). The
formula commit retries its push, since a merge may land meanwhile; only the bot edits the tag line. If main
moves during a bump, the run for the newer merge includes these entries.

## Tests

### D-040: Tests never touch the real Mac's state
Config, history and logs point at temporary folders, notifications are stubbed, and process tests start
their own `/bin/sleep` children. Renaming the binary isn't possible (copies of system binaries are killed by
code signing, and psutil names a symlinked one "sleep"), so the `sleeper` fixture patches
`proccontrol.group_of` to group exactly those children under a unique app name, and renames any real
process that would collide, so a plan can only match the test's own processes. `trap '' TERM` before
`exec` gives a child that ignores SIGTERM (an ignored signal stays ignored across exec); the fixture waits
until exec has replaced the shell.

### D-041: Tests wait for the state they assert
CI machines are slower than a developer's Mac. A UI test waits (`_until`) for the state it checks,
including focus, which Textual moves on the next turn of the event loop. Dialog buttons are pressed directly
rather than clicked by position, since a click can land before a relabelled button is laid out again. Fake
collectors return the current snapshot however often the tab's own timers ask.

### D-042: App rows split by owner in the Live tab
The collector reads each new process's owner once (`psutil` `username()`, which works for every user's
processes) and totals usage twice: per app (`Snapshot.apps`, for alerts and history, unchanged) and per
app and owner (`Snapshot.by_owner`, for the Live tab). An app with processes under two users, say the
user and root, gets a row for each, so hiding root's apps (`r`) removes only root's share rather than a
whole row the user's own processes are part of. A uid with no user name shows as `?`; the kernel &
short-lived row has no owner (`—`), since it is not one user's processes. The root toggle is not saved:
the dashboard opens showing everything, as before.

### D-043: Renamed from SysStat to spike-log, with a one-time migration
The migration part is superseded by D-046.

`sysstat` is taken: Homebrew's core repository has a `sysstat` formula (the Linux performance tools) and
PyPI has a `sysstat` package, so the app could never be installed by that name. It is now spike-log:
`spike-log` for the command, formula, distribution, folders and log file, `spike_log` for the Python
package (a module name can't contain `-`), `com.spike-log.agent` for the LaunchAgent and `SPIKE_LOG_*`
for the environment variables. The GitHub repository keeps its URL until its owner renames it.

Existing installs keep working without a manual step. Every command except `daemon` (which launchd
starts after the migration) runs `migrate.run()` first: it boots out and deletes the old
`com.sysstat.agent` login item, waits up to 5 seconds for the old menu bar app to release its lock, moves
`~/.config/sysstat`, `~/Library/Application Support/sysstat` and `~/Library/Logs/sysstat` to the new names
(never over a folder that already exists), and turns start at login back on only if it was on. If the old
app is still running (started by hand, not by launchd), the history stays where it is and the user is told
to quit it, so a live database is never moved. It does nothing when any `SPIKE_LOG_*_DIR` override is set
(tests, CI, the formula's test). `formula_renames.json` lets `brew upgrade` replace `sysstat` with
`spike-log`, and `install.sh` removes the old `~/.local/bin/sysstat` link once its target is gone.
`scripts/setup-release-bot.sh` also
replaces the deploy key under its old title. Until the release job points the formula at v0.3.0, it still
installs v0.2.0, which has no `spike-log` command, so this pull request must be released (it has the
`release` label) and Homebrew users upgrade after that. Version 0.3.0 marks the rename. Old changelog sections keep the old name: they describe those releases.

### D-044: Install docs and CI trust the formula, not the whole tap
Newer Homebrew versions refuse to load a formula from a third-party tap until the user trusts it (`brew trust`), so
`brew tap` and `brew install` alone fail with "untrusted tap". The README and the post-release install
check run `brew trust --formula huulam29/spike-log/spike-log`: it trusts this formula only, not anything
added to the tap later, the narrowest grant that makes the install work. The pre-release Homebrew check
installs from a local tap made with `brew tap-new`, which Homebrew trusts already, so it never saw this.

### D-045: Documents in levels; general rules as skills
Decided with the owner. The rules had spread across the README, AGENTS.md, ARCHITECTURE.md and this file,
so nothing said which of them could change. Now:

- **Levels**, read top-down: `docs/PRINCIPLES.md` (P1-P9, changed only by the owner), `docs/ARCHITECTURE.md`
  (how it is built), this file (why), and `docs/guides/` (usage, development, releasing in detail).
  Product promises, code rules and process rules became principles; UI rules such as "tables keep their
  place" stay decisions (D-030), which can change.
- **The README is brief**, in the style of a pull request description: what and why, features, measured
  evidence, install, a short command table, links. Its details moved to the guides; "How it works" moved
  to ARCHITECTURE.md §1.1.
- **AGENTS.md maps each kind of detail to its document**, so agents read and write at the right level.
- **General rules became skills**, written for any project: `pr-description`, `code-without-comments`,
  `changelog-entries`, `reliable-ui-tests`, `quiet-logging`, `performance-budget`. The same files are in
  the repository's `.claude/skills` (for anyone working here) and in the owner's `~/.claude/skills` (for
  their other projects). Agents other than Claude read the `SKILL.md` files directly. The release
  process stays in the releasing guide: it is specific to spike-log.
- The comment checker accepts references to the new documents and principles (`# P3`,
  `# see docs/guides/releasing.md`).

### D-046: No more migration from the old name
Decided with the owner once their own Mac had moved to spike-log: the code that carried old installs over
(`migrate.py`, `formula_renames.json`, the old-link cleanup in `install.sh`) and the notes about it are
removed, along with every other use of the old name except D-043 and the 0.3.0 changelog entry, which
record the rename. The GitHub repository is renamed to `spike-log` as well; GitHub redirects the old
address, so existing clones and taps keep working. An install still on the old name has to be moved by
hand: stop it, remove its login item, and move its three folders to the `spike-log` names.
`scripts/setup-release-bot.sh` replaces any key whose title ends in "release bot (CI)", which covers the
key created under the old name.

### D-047: spike-log guards itself
P1 is enforced at run time as well as measured: `guard.py` watches spike-log's own CPU, memory and threads
and acts before it can weigh on the Mac. Found by an audit that measured the running app (flat at ~46 MB
and ~0.45% CPU over hours) and stressed each part:
- **Slow down first.** Own CPU above 5% of one core over a minute (normal: ~0.5%) doubles the interval
  between samples, up to 8×; ten calm minutes below 2.5% halve it again. Sampling less often is the only
  lever that cuts every per-tick cost at once (process scan, `ps`, database) without losing coverage of
  any process.
- **Then stop.** Still above the limit at 8× slower, a memory footprint above 200 MB (normal: ~46 MB),
  or a thread that has not responded for 5 minutes (or 3 of its intervals, if longer) stops the process.
  Memory is not slowed down first: a footprint that grew that far is a leak, and only a new process
  gives the memory back.
- **Start again, but not in a loop.** After a stop the process starts again: through launchd (a non-zero
  exit, D-022) or, when started by hand, by launching a new copy. A third stop within an hour leaves it
  stopped with a clean exit, so launchd does not restart it, and a notification says so. Stops are kept
  in `guard.json` (the last 20), shown by `spike-log status` and the dashboard's Menu bar tab for a week.
- **Stalls.** A watchdog thread checks every 15 s that the monitor thread finished a tick and that the main
  thread answered a ping. Before stopping for a stall it writes every thread's stack to
  `stall-threads.txt` in the log folder, the one clue to where it hung. The clock is `time.monotonic`,
  which stops while the Mac sleeps, so waking up is not a stall.
- **Autorelease pool per tick.** The free-space lookup (D-006) calls Foundation on the monitor thread,
  which had no autorelease pool, so every call left its objects behind: 0.9 KB a call, 1.3 MB a day, with
  no end (measured: +2.6 MB over 3,000 calls, 0 with a pool). Each tick now runs inside one.
- **Alert bursts.** At most 5 alerts are shown a minute; more are stored and listed as usual (P3) and shown
  as one "More alerts" card or notification once the minute has passed. Every alert used to start its own
  `osascript` or card, so a burst (many apps over a limit at once, or a cooldown of 0: 420 alerts in one
  tick in the stress test) made spike-log a spike of its own.
- **Slow ticks don't spin.** The loop waits at least half the interval after a tick; before, a tick slower
  than the interval was followed by a 0.5 s wait, i.e. sampling almost without pause.
- **A stuck worker is not closed under its feet.** If the monitor thread does not stop within 10 s at quit,
  the database is left as it is (SQLite's WAL keeps it consistent) instead of being closed while in use.

The limits are fixed, not settings: they sit about 10× above normal use, so they only catch faults, and a
user should not have to tune them. The dashboard is not guarded: it runs only while someone looks at it,
and quitting it is one key.

### D-048: The history database can fail without taking spike-log with it
SQLite has no server and no pool: the daemon holds one connection, each dashboard one read-only connection,
and short commands open and close their own. What can fail is the file, so the daemon treats each failure
as the file's and keeps sampling and alerting (D-014):
- **Logged once.** Every database call goes through `Monitor._db`; the first failure of each kind of write
  is an error, repeats are DEBUG, and the first success after it says it works again. A sample that fails
  the same way is likewise logged in full once. Before, a lasting failure logged a traceback every 5 s,
  about 17,000 a day, and the log (4 MB) lost the lines that said why within an hour.
- **Deleted or moved file.** SQLite keeps writing to a file it has open even after it is deleted, so
  history went nowhere until a restart. The store remembers the file's device and inode; the daemon
  compares them at each sample (one `stat`) and starts a new file when they differ. Spikes still open
  move to it, written at their next event. The check is at the start of a sample, not inside a write,
  so a spike update never reaches the new file with the old file's row number.
- **Damaged file.** `SQLITE_CORRUPT` or `SQLITE_NOTADB` three times in a row for the same write moves
  the file aside, as start-up already does (`store.quarantine`), and starts a new one at once. Full or
  locked is never treated as damage. Repairing in place beats restarting through the guard (D-047): no gap
  in sampling, and no use of the restart budget. Tried on a real 40 MB file damaged under a running copy.
- **Cannot open at start-up.** The daemon used to crash, and launchd restarted it every 30 s for ever,
  each start costing a second or two of CPU. Now it runs without history, alerts still show, and it tries
  to open the file again every 30 s.

A dashboard keeps reading the file it opened; after a replacement it shows the new history once reopened.
