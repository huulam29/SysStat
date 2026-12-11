# Instructions for AI agents

SysStat is a macOS system monitor in Python: a menu bar app (rumps/PyObjC) run by a launchd agent, a
Textual dashboard, and a SQLite history. Read [README.md](README.md) for what it does and
[ARCHITECTURE.md](ARCHITECTURE.md) for how and why. macOS only; the main development Mac is Apple
Silicon.

## Commands

```bash
uv sync                      # dependencies from uv.lock (never edit uv.lock by hand)
uv run pytest -q             # the whole suite, ~40 s
uv run ruff check src tests scripts   # lint; add --fix for the safe automatic fixes
./sysstat                    # the dashboard from this checkout
./sysstat daemon --headless  # the collector without the menu bar
```

Run the tests and ruff before every commit; CI fails a pull request on any lint finding. Tests point config, history and logs at temporary
folders (`tests/conftest.py`) and stub out notifications; keep it that way: never let a test touch
`~/.config/sysstat`, `~/Library/Application Support/sysstat`, the real LaunchAgent, or the user's
running menu bar app. To try the daemon by hand, set `SYSSTAT_CONFIG_DIR`, `SYSSTAT_DATA_DIR` and
`SYSSTAT_LOG_DIR` to a scratch folder.

## Every change

- **Work on a branch and open a pull request.** Nobody pushes to `main`; the repository's rules
  require a reviewed pull request. Pull requests are merged with **Squash and merge** (main's history
  is linear). Merge `main` into your branch to resolve conflicts; don't rebase or force-push shared
  branches.
- **Add a changelog entry** under `## [Unreleased]` in [CHANGELOG.md](CHANGELOG.md), grouped as Added,
  Changed, Fixed (Keep a Changelog), written for users: what changed and why it matters. If two
  branches both add entries, keep both when resolving the conflict.
- **Update the docs** the change affects: README.md for behaviour users see, ARCHITECTURE.md for
  design decisions and their reasons.
- Add or update tests for the behaviour you change; a bug fix gets a test that fails without it.

## Versions and releases (don't do CI's job)

- **Don't change the version** in `pyproject.toml`, `uv.lock` or the changelog headings yourself. After
  the merge, CI bumps the patch version (0.2.0 → 0.2.1) and moves the Unreleased entries into that
  version's section.
- Only when the user asks for a **minor or major** version: run `scripts/bump-version.sh minor` (or
  `major`) on the branch. CI then keeps that version.
- **Don't edit the formula's `tag:` line** in `Formula/sysstat.rb`; the release job sets it.
- **Releasing is the user's decision.** A pull request is released after the merge only if it has the
  `release` label; add it only when the user asks for a release. Don't create tags or GitHub releases
  by hand.
- **Leave the release bot alone.** Its commits on main (`Version X.Y.Z [skip ci]`,
  `Formula: sysstat X.Y.Z [skip ci]`, trailer `Release-Bot: yes`) mark where versions start: don't
  edit, revert or imitate them. Don't touch the deploy key, the `RELEASE_DEPLOY_KEY` secret, the
  repository's rulesets, or re-run `scripts/setup-release-bot.sh` unless the user asks.
- Details: README.md, "Versions and releases"; ARCHITECTURE.md, section 3a.

## Code conventions

- **Logging:** don't log routine, successful polling or per-tick work at INFO (it buries what
  matters). Log start/stop, alerts, state changes, warnings and errors; per-tick detail goes to DEBUG
  (`SYSSTAT_DEBUG=1`).
- **The menu bar's main thread only draws.** Sampling, alert evaluation and database work run on the
  monitor thread; AppKit calls from it go through `PyObjCTools.AppHelper.callAfter`.
- **Stay light:** SysStat must not be one of the things it reports. Measure CPU and memory before and
  after anything that runs every tick (README, "Staying out of the way").
- **A delivered alert beats a stored one:** notify first, then write; a database error must never
  cost an alert.
- **Dashboard tables keep their place:** refresh them with `tui/common.py`'s `refill()`, which keeps
  the selected row and scroll position; a view that polls must not move while the user reads it.
- **Settings** are validated against `config.LIMITS`; add a limit for any new number.
- Processes: never quit, signal or change anything outside SysStat without the user confirming it in
  the UI (see `proccontrol.py` and its protections).

## Lint rules

The rules are in `pyproject.toml` under `[tool.ruff]`: pyflakes, pycodestyle (lines up to 120), import
order, bugbear, pyupgrade (Python 3.11+), simplifications, performance, naming, pytest style, asyncio
pitfalls, bandit security checks and pylint's error and warning checks. Fix what ruff reports; don't
silence it. When a finding is a deliberate exception, put `# noqa: CODE (reason)` on that line, with the
reason, as the code already does (Objective-C selector names, SQL built from a fixed list of
table names). Change the rule list in `pyproject.toml` only when the user agrees, and add a comment for
every rule that is ignored. Formatting (`ruff format`) is not enforced.

## CI

`.github/workflows/ci.yml`: tests on Intel macOS (fast to start), ruff, shellcheck and a dependency audit on every pull
request; the Homebrew install check only when packaging files change (formula, `pyproject.toml`,
`uv.lock`, the `sysstat` launcher, `paths.py`, the CLI entry points, the version scripts, the workflow),
before every release, and weekly. Then, on main only, the version and release jobs; a plain merge never
waits for the Homebrew check. If you add a file the
installed app depends on in a new way, add it to the `changes` job's list. Homebrew jobs must stay on
Apple Silicon: Homebrew has no prebuilt packages for Intel, so an install there compiles Rust and LLVM
(30+ minutes). In tests, wait for the state you assert (`_until` in `tests/test_tui.py`), including
focus, which Textual moves a moment after the code asks: CI machines are slower than yours.
`apple-silicon.yml` runs the tests
on Apple Silicon weekly. A red CI that is "not acquired by Runner" or "higher priority waiting request"
is a runner problem, not a test failure: re-run it.
