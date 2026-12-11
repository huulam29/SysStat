# Developing spike-log

Setting up, testing, linting and what CI checks. The rules that never change are in
[PRINCIPLES.md](../PRINCIPLES.md); the general working rules (PR format, no comments, changelog, tests,
logging, performance) are skills in [.claude/skills](../../.claude/skills).

## Setup

macOS and [uv](https://docs.astral.sh/uv/) (`brew install uv`). From the checkout:

```bash
uv sync                      # dependencies from uv.lock (never edit uv.lock by hand)
./spike-log                  # the dashboard from this checkout
./spike-log daemon --headless # the collector without the menu bar
```

`./install.sh` links `spike-log` into `~/.local/bin` and installs the login item; see
[usage.md](usage.md#install-from-a-git-checkout). To try the daemon by hand without touching your own
settings and history, set `SPIKE_LOG_CONFIG_DIR`, `SPIKE_LOG_DATA_DIR` and `SPIKE_LOG_LOG_DIR` to a
scratch folder (set any of them and the SysStat migration is skipped too).

## Tests

```bash
uv run pytest -q             # the whole suite, ~40 s
```

`tests/conftest.py` points config, history and logs at temporary folders and stubs out notifications
(P6). Dashboard tests wait for the state they assert with `_until` in `tests/test_tui.py`, focus
included (D-041). A bug fix gets a test that fails without it.

## Lint

```bash
scripts/lint.sh              # ruff and the comment check; --fix applies ruff's safe fixes
```

- **Ruff**, configured in `pyproject.toml` under `[tool.ruff]`. The chosen rule families and every
  ignored rule are explained in D-002. Fix what ruff reports; a deliberate exception gets a bare
  `# noqa: CODE` on its line and a line in D-002 saying why. The rule list changes only when the owner
  agrees. Formatting (`ruff format`) is not enforced.
- **No comments** (P5, D-001): `scripts/check_comments.py` fails on any comment in Python, shell
  scripts, the `spike-log` launcher, the workflows, the formula and `pyproject.toml`, except tool
  pragmas, a shebang and short references (`# D-014`, `# see ARCHITECTURE.md §3a`, at most 60
  characters), and on multi-line docstrings. Scripts explain their usage with `-h`/`--help`.

## CI

`.github/workflows/ci.yml` runs on every pull request: tests on Intel macOS (fast to start), lint (ruff
and the comment check), shellcheck and a dependency audit. A pull request fails on any test failure or
lint finding.

- The **Homebrew install check** runs only when packaging files change (formula, `formula_renames.json`,
  `pyproject.toml`, `uv.lock`, the `spike-log` launcher, `paths.py`, `migrate.py`, the CLI entry points,
  the version scripts, the workflow), before every release, and weekly. Add a file to the `changes` job's
  list if the installed app comes to depend on it in a new way.
- On `main` only: the version and release jobs ([releasing.md](releasing.md)). A plain merge never waits
  for the Homebrew check. Homebrew jobs stay on Apple Silicon (D-037).
- `apple-silicon.yml` runs the tests on Apple Silicon weekly.
- A red check that says "not acquired by Runner" or "higher priority waiting request" is a runner
  problem: re-run it.

## Where things are written down

See [AGENTS.md](../../AGENTS.md#documents): it maps each kind of detail to its document.
