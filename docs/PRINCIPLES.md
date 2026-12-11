# Principles

The rules spike-log does not bend. Everything else in [ARCHITECTURE.md](ARCHITECTURE.md) and
[DECISIONS.md](DECISIONS.md) can change when there is a better reason; these can't. Only the project's
owner changes this file, explicitly. A change that would break a principle is not made, however
small: raise it with the owner instead.

## Product promises

- **P1. Stay light.** spike-log must never be one of the things it reports. Work that runs on every
  tick or poll is measured (CPU and memory, before and after) and the numbers go in the pull request.
  See ARCHITECTURE.md §7 and D-017.
- **P2. Nothing outside spike-log changes without your confirmation.** No app is quit, signalled or
  changed unless you confirm it in the UI; spike-log never acts on its own. See ARCHITECTURE.md §6.1.
- **P3. An alert is never lost.** Deliver first, store second: a database error must never cost an
  alert. See D-014.
- **P4. Your data stays on your Mac.** No network access, no telemetry. History, settings and logs live
  only in your home folder.

## Code rules

- **P5. No comments in code.** Code explains itself; the reasons are numbered decisions in
  DECISIONS.md, cited only where a line would look wrong without them (`# D-014`). Lint enforces it.
  See D-001.
- **P6. Tests never touch your real Mac.** No test reads or writes your real settings, history, logs,
  login item or running menu bar app, and none sends a real notification. See D-040.

## Process rules

- **P7. Every change goes through a branch and a reviewed pull request,** merged with Squash and merge.
  Nobody pushes to `main`; conflicts are resolved by merging `main` in, never by rewriting shared history.
- **P8. Every change carries its tests, its changelog entry and its doc updates.** A bug fix comes with
  a test that fails without it.
- **P9. CI owns the version numbers, and releasing is the owner's call.** Versions are set by CI or by
  `scripts/bump-version.sh` when the owner asks for a minor or major version; a release happens only
  when the owner asks; the release bot, its key and its commits are left alone.
  See [guides/releasing.md](guides/releasing.md) and D-039.
