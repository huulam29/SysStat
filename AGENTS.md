# Instructions for AI agents

spike-log is a macOS menu bar app in Python (rumps/PyObjC, run by a launchd agent) with a Textual
dashboard and a SQLite history. macOS only; the main development Mac is Apple Silicon.

## Documents

The README is brief on purpose. Details live in levels below it; read the level you need, and write
new details at the right level, never in the README.

| Level | Document | Holds | Update it when |
|---|---|---|---|
| 1 | [docs/PRINCIPLES.md](docs/PRINCIPLES.md) | The rules that never change (P1-P9) | Never: only the owner edits it |
| 2 | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How spike-log is built and fits together | The design changes |
| 3 | [docs/DECISIONS.md](docs/DECISIONS.md) | Why: numbered decisions the code cites (`# D-014`) | A change makes or replaces a decision |
| Guide | [docs/guides/usage.md](docs/guides/usage.md) | Every command, key, file; install and uninstall details | Behaviour users see changes |
| Guide | [docs/guides/development.md](docs/guides/development.md) | Setup, tests, lint, CI | The way we build or check changes |
| Guide | [docs/guides/releasing.md](docs/guides/releasing.md) | Versions, releases, the release bot | The release process changes |
| Top | [README.md](README.md) | What and why, features, evidence, install, a short command table | Only for a new feature, a new measurement or a new install step: one short line |
| Top | [CHANGELOG.md](CHANGELOG.md) | Changes per version, for users | Every change (skill `changelog-entries`) |

Keep the README in the style of a pull request description: short phrases, no explanations. Anything
longer goes in a guide, ARCHITECTURE.md or DECISIONS.md, and the README links to it.

## Principles come first

Read [docs/PRINCIPLES.md](docs/PRINCIPLES.md) before changing anything. They are not negotiable: never
edit that file, and if a request would break a principle, stop and ask the owner instead of finding a
way around it.

## Skills

General working rules are skills in [.claude/skills](.claude/skills). Claude Code loads them by itself;
other agents read the `SKILL.md` files directly. Use them for every change here:

| Skill | Use it for |
|---|---|
| `pr-description` | Every pull request description |
| `code-without-comments` | All code: no comments, reasons go to DECISIONS.md (P5) |
| `changelog-entries` | The Unreleased entry every change needs (P8) |
| `reliable-ui-tests` | Dashboard and async tests; flaky or CI-only failures |
| `quiet-logging` | Any logging; nothing routine at INFO (`SPIKE_LOG_DEBUG=1` for more) |
| `performance-budget` | Anything that runs every tick or poll (P1) |

## Commands

```bash
uv sync                       # dependencies from uv.lock (never edit uv.lock by hand)
uv run pytest -q              # the whole suite, ~40 s
scripts/lint.sh               # ruff and the comment check (--fix applies ruff's safe fixes)
./spike-log                   # the dashboard from this checkout
./spike-log daemon --headless # the collector without the menu bar
```

Run the tests and `scripts/lint.sh` before every commit; CI fails a pull request on either. Never let a
test or a manual run touch the owner's real settings, history, login item or menu bar app (P6); details
in [docs/guides/development.md](docs/guides/development.md).

## Every change

- A branch and a pull request, merged with Squash and merge (P7); merge `main` in for conflicts.
- Tests, a changelog entry and the docs the change affects, at the right level above (P8).
- A pull request description from the `pr-description` skill.
- Versions and releases are CI's and the owner's (P9): read
  [docs/guides/releasing.md](docs/guides/releasing.md#for-agents) before touching a version, the
  formula, the `release` label or anything of the release bot's.

## spike-log's own conventions

- **The menu bar's main thread only draws** (D-015): sampling, alerts and database work run on the
  monitor thread; AppKit calls from it go through `PyObjCTools.AppHelper.callAfter`.
- **Notify first, then write** (P3, D-014).
- **Dashboard tables keep their place** (D-030): refresh them with `tui/common.py`'s `refill()`.
- **Settings** are validated against `config.LIMITS` (D-028); add a limit for any new number.
- **Quitting apps** always goes through the confirmation in the UI (P2, ARCHITECTURE.md §6.1).
- **Lint exceptions** are a bare `# noqa: CODE` plus a line in D-002; the rule list changes only when
  the owner agrees.
