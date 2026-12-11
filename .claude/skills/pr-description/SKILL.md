---
name: pr-description
description: Write or rewrite a pull request description in the short four-section format (Why, What changes, Result, Testing metrics). Use whenever you open a pull request, edit its description, or draft one for someone.
---

# Pull request descriptions

A reviewer should take the description in at a glance. Use exactly these sections, in this order:

- **Why**: two sentences on why the pull request exists.
- **What changes**: a high-level summary, 2-4 sentences or bullets. Not a file-by-file list.
- **Result**: what is different once it is merged, at most 5 bullets.
- **Testing metrics**: measurable numbers (tests passed, time, CPU or memory before and after, run
  times) and which tests and checks were run, at most 10 bullets.

Each bullet is a short phrase with no explanation: "Add a comment check to lint and CI", "Tests: 120
passed". No parentheticals, no "so that ...", no reasoning. Details belong in the commits, the project's
decision records or its architecture document, not the description.

Numbers in Testing metrics are ones you measured in this work, not estimates. If a check could not
run, say so in one bullet ("Homebrew install: not run locally") rather than leaving it out.

Example:

```markdown
## Why
Alert cards had no close button, unlike macOS banners. Users expect the familiar ×.

## What changes
- Add an × close button at each card's top right
- Move the time left of it

## Result
- × closes the card, like Dismiss
- Dismiss and Open dashboard unchanged

## Testing metrics
- Tests: 123 passed (1 new)
- Lint: clean
- Real card rendered and checked
```

Keep any attribution line the environment requires at the end.
