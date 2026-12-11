---
name: quiet-logging
description: Keep logs useful by not logging routine polling, heartbeats or per-tick success at INFO, and keep log viewers still while the user reads. Use when adding or reviewing logging, access logs, background loops, health checks, or a UI that shows a live log.
---

# Quiet logging

Routine lines bury the ones that matter.

## What to log at INFO

- Start and stop, configuration loaded, state changes.
- Writes and actions with effects (a record stored, a process quit, an alert sent).
- Warnings and errors (for a server: 4xx and 5xx responses).

## What not to log at INFO

- Successful polling, heartbeats and health checks: a UI polling `GET /api/status` every few seconds,
  a timer tick, a sample taken.
- Per-iteration detail of a loop that runs all the time.

Put those behind an opt-in switch: DEBUG level, or an environment variable such as `APP_DEBUG=1`, so
they are there when debugging and absent otherwise.

## Log viewers that poll

A view that polls a log or any trimmed buffer must not move while the user reads it:

- With auto-follow off, show a frozen snapshot plus an "N new lines" notice instead of scrolling.
- Turn auto-follow off as soon as the user scrolls up; turn it back on only when they return to the
  bottom or ask for it.
