---
name: performance-budget
description: Measure CPU and memory before and after any change to code that runs on every tick, poll, frame or request, and report the numbers. Use when changing a background loop, sampler, timer, polling UI, request handler or anything always-on, or when a tool must stay light.
---

# Performance budget

Always-on code is paid for continuously. Measure it; don't estimate it.

## Before and after

1. Run the unchanged code under realistic load and record CPU (% of one core) and memory (footprint
   or RSS) over a fixed window, for example 60 s, after start-up has settled.
2. Make the change and measure the same way, on the same machine, with the same load.
3. If the work per tick is the point, time one tick too (for example milliseconds per sample).
4. Put both sets of numbers in the pull request's testing metrics: "Menu bar app: 0.5% -> 0.3% CPU".

## How to measure

- CPU over a window: total CPU time at start and end (`ps -o time=`, `psutil.Process().cpu_times()`),
  divided by the wall time. A single `%cpu` snapshot is a decaying average and misleads.
- Memory: the footprint the OS reports (on macOS, the figure Activity Monitor shows), not virtual size;
  expect it to fluctuate as idle pages are compressed.
- Exclude start-up from steady-state numbers, but say what start-up costs if it is large.

## Keeping it light

- Do per-tick work only when its result is needed (fill a menu when it opens; redraw only on change).
- Batch or coalesce timers; lower the priority of background work.
- Cache what doesn't change between ticks (names of processes already seen).
- If a change costs more, say so with the numbers and why it is worth it.
