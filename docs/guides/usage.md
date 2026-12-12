# Using spike-log

Everything the [README](../../README.md) leaves out: every command, key and file.

## Commands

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

## Files

| Path | Contents |
|---|---|
| `~/.config/spike-log/config.toml` | Settings (reloaded automatically by the agent) |
| `~/Library/Application Support/spike-log/history.db` | SQLite history, pruned to 7 days |
| `~/Library/Application Support/spike-log/guard.json` | When and why spike-log last stopped itself |
| `~/Library/Logs/spike-log/` | Agent logs (errors, alerts, state changes; `SPIKE_LOG_DEBUG=1` for more) |

## When spike-log uses too much itself

spike-log watches its own use and steps back before it can slow your Mac down:

- Above 5% CPU for a minute, it samples less often (up to 8×) until it is light again; the menu shows
  "sampling N× less often" meanwhile.
- If that is not enough, or its memory passes 200 MB, or it stops responding for 5 minutes, it stops
  itself, tells you in a notification, and starts again.
- After a third stop within an hour it stays stopped: start it again with `spike-log start`.
- More than 5 alerts in a minute are shown as one "More alerts"; all of them stay in Recent alerts and
  the Alerts tab.

`spike-log status` and the dashboard's Menu bar tab show the last stop for a week; the log has the details,
and `stall-threads.txt` in the log folder shows where it hung after a stall.

If the history database can't be written (disk full, file deleted or damaged), alerts keep working.
A deleted file is replaced and a damaged one is moved aside as `history.db.damaged-<time>`; either way
history continues in a new file. The log says once when it stopped working and once when it works again.

## Versions

The version is shown by `spike-log --version` and `spike-log status`, in the dashboard's header, and at the
bottom of the menu bar menu. `spike-log status` and the dashboard's Menu bar tab also show the version the
menu bar app is running, and say so when it is older than the installed one (after an upgrade it keeps
running until it is restarted).

## Install with Homebrew

```bash
brew tap huulam29/spike-log https://github.com/huulam29/spike-log
brew trust --formula huulam29/spike-log/spike-log
brew install spike-log
```

Homebrew installs only from taps and formulae you trust; `brew trust --formula` trusts this one formula,
not everything in the tap (D-044). On an older Homebrew that answers "Unknown command: trust", skip that
line: it doesn't need it. Homebrew builds the formula from source, so it needs current Command Line
Tools (Software Update, or `xcode-select --install`).

- Upgrade: `brew update && brew upgrade spike-log`, then `spike-log stop && spike-log start`.
- Homebrew does not start the menu bar app: run `spike-log start`, and `spike-log install-agent` to
  start it at login.

## Install from a git checkout

```bash
./install.sh            # venv via uv, `spike-log` in ~/.local/bin, menu bar agent at login
./install.sh --no-agent # skip the agent
```

Requires macOS and [uv](https://docs.astral.sh/uv/) (`brew install uv`). Use one method or the other,
not both: each puts its own `spike-log` on your PATH.

## Uninstall

Homebrew: `spike-log stop && spike-log uninstall-agent`, then `brew uninstall spike-log`. Settings and
history stay in `~/.config/spike-log` and `~/Library/Application Support/spike-log` until you delete them.

Git checkout:

```bash
./uninstall.sh          # keeps config and history
./uninstall.sh --purge  # deletes them too
```

How spike-log measures, alerts and stays light: [ARCHITECTURE.md](../ARCHITECTURE.md) §1 and §7.
