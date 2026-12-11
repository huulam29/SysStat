---
name: code-without-comments
description: Write self-explaining code with no explanatory comments, recording the reasons as numbered decision records instead. Use when writing or editing code in a project that keeps decisions in a decisions file (DECISIONS.md, ADRs) or forbids comments, and whenever you are about to write a comment that explains why.
---

# Code without comments

Code explains itself; the reasons behind it are written down where they can be read as a whole: a
numbered decisions file (for example `DECISIONS.md` with D-001, D-002, ...) or the architecture
document. Comments drift from the code; a decision record is kept current.

## Make the code say it

- Put the unit in the name: `GRACE_SECONDS`, `MAX_RSS_BYTES`.
- Name a condition: `pid_reused = cpu_time < previous_cpu_time`, then `if pid_reused:`.
- Extract a function whose name says what the block does.
- Compute a number from what it means: `int(5 * 60 / INTERVAL_SECONDS)`, not `150`.
- In tests, put the point in the assertion message or a variable name:
  `assert sent == ["High CPU"], "notified although the database failed"`.
- Scripts explain their usage by printing it (`usage()` on `-h`/`--help`), not with a header comment.

## Record the why

A reason, trade-off, workaround or "don't change this because" becomes a decision record:

- Take the next free number; never renumber.
- Title it with the decision itself ("A delivered alert beats a stored one"), then say what was decided
  and why, including the alternative that was rejected.
- When a decision replaces another, mark the old one "Superseded by D-0NN" rather than deleting it.
- How the system fits together goes in the architecture document, not a decision.

## What a comment may still be

- A **short reference** where the code would look wrong without it: `# D-014` or
  `# see ARCHITECTURE.md §3a`, at most 60 characters, nothing else on the comment.
- **Tool pragmas**, bare: `# noqa: CODE`, `# type: ignore[...]`, `# pragma: ...`, `# fmt: ...`,
  `# shellcheck disable=...`. The reason for a pragma goes in the decisions file, not after it.
- A **shebang** on line 1.
- **Docstrings** are one line: what the module, class or function is for, pointing to a decision for more
  (`"""Take the single-instance lock, retrying briefly (D-019)."""`).

Never commit commented-out code, TODO notes or section dividers. If the project has a comment checker
in its lint, run it before committing.
