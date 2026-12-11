# Instructions for AI agents

spike-log is a macOS system monitor in Python: a menu bar app (rumps/PyObjC) run by a launchd agent, a
Textual dashboard, and a SQLite history. Read [README.md](README.md) for what it does,
[ARCHITECTURE.md](ARCHITECTURE.md) for how it is built and [DECISIONS.md](DECISIONS.md) for why the code
is the way it is. macOS only; the main development Mac is Apple Silicon.

## Commands

```bash
uv sync                      # dependencies from uv.lock (never edit uv.lock by hand)
uv run pytest -q             # the whole suite, ~40 s
scripts/lint.sh              # ruff and the comment check; scripts/lint.sh --fix applies ruff's safe fixes
./spike-log                    # the dashboard from this checkout
./spike-log daemon --headless  # the collector without the menu bar
```

Run the tests and `scripts/lint.sh` before every commit; CI fails a pull request on any test failure or
lint finding. Tests point config, history and logs at temporary folders (`tests/conftest.py`) and stub
out notifications; keep it that way: never let a test touch `~/.config/spike-log`,
`~/Library/Application Support/spike-log`, the real LaunchAgent, or the user's running menu bar app. To
try the daemon by hand, set `SPIKE_LOG_CONFIG_DIR`, `SPIKE_LOG_DATA_DIR` and `SPIKE_LOG_LOG_DIR` to a scratch
folder.

## No comments in code; record decisions instead

Don't write comments. Code explains itself; decisions are written down where they can be read as a
whole (DECISIONS.md, D-001). This holds for Python, shell scripts, the `spike-log` launcher, the GitHub
workflows, the Homebrew formula and `pyproject.toml`, and `scripts/check_comments.py` enforces it.

- **Make the code say it.** Put the unit in the name (`GRACE_SECONDS`), name a condition
  (`pid_reused = ...`), extract a function, compute a number from what it means
  (`int(5 * 60 / INTERVAL_SECONDS)` rather than `150`). In tests, put the point in the assertion
  message (`assert sent == ["High CPU"], "notified although the database failed"`) or a variable name.
- **Record the why.** A reason, trade-off, workaround or "don't change this because" goes in
  DECISIONS.md as a new numbered entry (next free number; never renumber; mark a replaced entry
  "Superseded by D-0NN"). How the system fits together goes in ARCHITECTURE.md.
- **Reference it only where the code would look wrong without it:** a trailing `# D-014` or
  `# see ARCHITECTURE.md §3a`, at most 60 characters, nothing else on the comment.
- **Docstrings are one line:** what the module, class or function is for. Point to the decision for more
  (`"""Take the single-instance lock, retrying briefly (D-019)."""`).
- **Allowed otherwise:** tool pragmas only (`# noqa: CODE`, `# type: ignore[...]`, `# pragma: ...`,
  `# fmt: ...`, `# shellcheck disable=...`) and a shebang. A pragma carries no explanation; its reason
  goes in DECISIONS.md (D-002 lists the lint exceptions).
- **Help text is code:** a script explains its usage by printing it (`usage()` with `-h`/`--help`), not
  with a header comment.
- Don't commit commented-out code, TODO notes or section dividers.

## Every change

- **Work on a branch and open a pull request.** Nobody pushes to `main`; the repository's rules
  require a reviewed pull request. Pull requests are merged with **Squash and merge** (main's history
  is linear). Merge `main` into your branch to resolve conflicts; don't rebase or force-push shared
  branches.
- **Add a changelog entry** under `## [Unreleased]` in [CHANGELOG.md](CHANGELOG.md), grouped as Added,
  Changed, Fixed (Keep a Changelog), written for users: what changed and why it matters. If two
  branches both add entries, keep both when resolving the conflict.
- **Update the docs** the change affects: README.md for behaviour users see, ARCHITECTURE.md for the
  design, DECISIONS.md for every decision the change makes or replaces.
- Add or update tests for the behaviour you change; a bug fix gets a test that fails without it.

## Pull request descriptions

Keep them short: a reviewer should take them in at a glance. Use exactly these sections:

- **Why**: two sentences on why this pull request exists.
- **What changes**: a high-level summary in 2-4 sentences or bullets. Not a file-by-file list.
- **Result**: what is different once it is merged, at most 5 bullets.
- **Testing metrics**: measurable numbers (tests passed, time, CPU or memory before and after, run
  times) and which tests and checks were run, at most 10 bullets.

Each bullet is a short phrase, no explanation ("Add a comment check to lint and CI", "Tests: 120
passed"). Details belong in the commits, DECISIONS.md or ARCHITECTURE.md, not the description.

## Versions and releases (don't do CI's job)

- **Don't change the version** in `pyproject.toml`, `uv.lock` or the changelog headings yourself. After
  the merge, CI bumps the patch version (0.2.0 → 0.2.1) and moves the Unreleased entries into that
  version's section.
- Only when the user asks for a **minor or major** version: run `scripts/bump-version.sh minor` (or
  `major`) on the branch. CI then keeps that version.
- **Don't edit the formula's `tag:` line** in `Formula/spike-log.rb`; the release job sets it.
- **Releasing is the user's decision.** A pull request is released after the merge only if it has the
  `release` label; add it only when the user asks for a release. Don't create tags or GitHub releases
  by hand.
- **Leave the release bot alone.** Its commits on main (`Version X.Y.Z [skip ci]`,
  `Formula: spike-log X.Y.Z [skip ci]`, trailer `Release-Bot: yes`) mark where versions start: don't
  edit, revert or imitate them. Don't touch the deploy key, the `RELEASE_DEPLOY_KEY` secret, the
  repository's rulesets, or re-run `scripts/setup-release-bot.sh` unless the user asks.
- Details: README.md, "Versions and releases"; ARCHITECTURE.md, section 3a.

## Code conventions

- **Logging:** don't log routine, successful polling or per-tick work at INFO (it buries what
  matters). Log start/stop, alerts, state changes, warnings and errors; per-tick detail goes to DEBUG
  (`SPIKE_LOG_DEBUG=1`).
- **The menu bar's main thread only draws** (D-015). Sampling, alert evaluation and database work run on
  the monitor thread; AppKit calls from it go through `PyObjCTools.AppHelper.callAfter`.
- **Stay light:** spike-log must not be one of the things it reports. Measure CPU and memory before and
  after anything that runs every tick (README, "Staying out of the way").
- **A delivered alert beats a stored one** (D-014): notify first, then write; a database error must never
  cost an alert.
- **Dashboard tables keep their place** (D-030): refresh them with `tui/common.py`'s `refill()`; a view
  that polls must not move while the user reads it.
- **Settings** are validated against `config.LIMITS` (D-028); add a limit for any new number.
- Processes: never quit, signal or change anything outside spike-log without the user confirming it in
  the UI (ARCHITECTURE.md §6.1).

## Lint rules

Ruff, configured in `pyproject.toml` under `[tool.ruff]`; the chosen families and every ignored rule are
explained in D-002. Fix what ruff reports; don't silence it. A deliberate exception gets a bare
`# noqa: CODE` on its line and a line in D-002 saying why. Change the rule list only when the user
agrees, and record the change in D-002. Formatting (`ruff format`) is not enforced.

## CI

`.github/workflows/ci.yml` runs on every pull request: tests on Intel macOS (fast to start), lint (ruff
and the comment check), shellcheck and a dependency audit. The Homebrew install check runs only when
packaging files change (formula, `pyproject.toml`, `uv.lock`, the `spike-log` launcher, `paths.py`, the CLI
entry points, the version scripts, the workflow), before every release, and weekly; if you add a file the
installed app depends on in a new way, add it to the `changes` job's list. Then, on main only, the version
and release jobs; a plain merge never waits for the Homebrew check. Homebrew jobs stay on Apple Silicon
(D-037). `apple-silicon.yml` runs the tests on Apple Silicon weekly.

In tests, wait for the state you assert (`_until` in `tests/test_tui.py`), including focus (D-041): CI
machines are slower than yours. A red CI that is "not acquired by Runner" or "higher priority waiting
request" is a runner problem, not a test failure: re-run it.
