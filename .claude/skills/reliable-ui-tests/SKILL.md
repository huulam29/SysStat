---
name: reliable-ui-tests
description: Write UI and async tests that pass on slow CI machines by waiting for the state they assert, and tell real failures from CI runner problems. Use when writing or fixing UI, terminal-UI or async tests, and when a test is flaky or fails only in CI.
---

# Reliable UI tests

CI machines are slower and busier than yours. A test that assumes the UI has caught up after a fixed
pause passes locally and fails there.

## Wait for the state you assert

- Never `sleep` and hope. Poll for the condition with a timeout: a helper like
  `await until(lambda: table.row_count == 3, timeout=5)`, then assert.
- Wait for **focus** too: after opening a screen or dialog, wait until the widget you will press keys
  on is focused before sending keys.
- Wait for the specific state, not a proxy: the row's text, the dialog's result, the file's contents.
- A failed wait should say what it waited for, so the CI log explains itself.

## Keep tests isolated

- Point configuration, data and logs at temporary folders; stub notifications and anything that
  reaches outside the test (the real login items, running apps, the network).
- Fake collectors and clocks return the current state on every call; a fake that runs out of values
  (`StopIteration`) is a test bug, not a flake.

## Flaky or red in CI

- Reproduce under load first (run the test in a loop, or with other work running) before changing it.
- Fix the wait, not the timeout: a longer timeout only hides a missing condition.
- A failure that says the job was "not acquired by Runner", a "higher priority waiting request", or a
  runner that never started is a CI infrastructure problem, not a test failure: re-run it.
