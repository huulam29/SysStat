# spike-log

A small macOS menu bar app that catches what slowed your Mac down. It alerts you when CPU, memory or
disk stays past a limit, and keeps a 7-day log of every spike with **the apps that caused it**.

## Why

Slowdowns are short and rarely happen while you're watching; by the time you look, the cause is gone.
spike-log answers the question afterwards: *what was my Mac doing just then?*

## Features

- CPU and memory in the menu bar, top apps in its menu
- Alerts that stay on screen until dismissed, naming the app behind them
- 7 days of per-app CPU and memory history, every spike with its start, peak and end
- Terminal dashboard: live view, history, alerts, settings
- Quit a runaway app from the dashboard, only after you confirm
- System processes included, not just your own
- Data stays on your Mac: no network, no telemetry
- Guards itself: slows down, then stops, if it ever goes over 5% CPU or 200 MB

## Evidence

Measured on an M-series Mac with ~500 processes; spike-log records its own usage too.

| Part | CPU (% of one core) | Memory |
|---|---|---|
| Menu bar app (always on) | ~0.5–0.6% | ~45 MB |
| Dashboard, Live tab | ~1.2% | ~55 MB, only while open |
| Dashboard, other tabs | ~0.1–0.3% | |

- Tests on every pull request (Intel macOS), weekly on Apple Silicon
- Every release installed with Homebrew on a fresh machine by CI

## Install

```bash
brew tap huulam29/spike-log https://github.com/huulam29/spike-log
brew trust --formula huulam29/spike-log/spike-log
brew install spike-log
```

- Then `spike-log start`, or start it from the dashboard's **Menu bar** tab
- From a git checkout: `./install.sh`

## Use

| Command | What it does |
|---|---|
| `spike-log` | Open the dashboard |
| `spike-log start` / `stop` | Start or stop the menu bar app |
| `spike-log install-agent` | Start it at login |
| `spike-log status` | Version, state and file locations |

Every command, key and file: [docs/guides/usage.md](docs/guides/usage.md).

## Documentation

- [Usage](docs/guides/usage.md): commands, dashboard keys, files, uninstall
- [Principles](docs/PRINCIPLES.md): the rules that don't change
- [Architecture](docs/ARCHITECTURE.md): how it is built
- [Decisions](docs/DECISIONS.md): why the code is the way it is
- [Development](docs/guides/development.md) and [releasing](docs/guides/releasing.md)
- [Changelog](CHANGELOG.md)
- For AI agents: [AGENTS.md](AGENTS.md)
