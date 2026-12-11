#!/usr/bin/env python3
"""SysStat's version: read it, pick the next one, and write it everywhere it lives.

Used by scripts/bump-version.sh (a pull request that sets its own version) and by CI after each merge
to main (see .github/workflows/ci.yml, jobs `version` and `release`).

  version.py current                     print the version in pyproject.toml
  version.py next patch|minor|major      print the version after the current one
  version.py plan BASE_VERSION           after a merge: what CI should do, given the version on main
                                         before the merge. Prints "bump X.Y.Z" or "none".
  version.py bump X.Y.Z [--entry TEXT]   move CHANGELOG.md's Unreleased entries into a dated X.Y.Z
                                         section (TEXT becomes the entry if there are none) and set
                                         X.Y.Z in pyproject.toml and uv.lock
  version.py formula-tag                 print the version the Homebrew formula installs
  version.py set-formula X.Y.Z           make the formula install tag vX.Y.Z (done when releasing)

Rules for a merge (`plan`):
  - the pull request changed the version  -> it chose its own; only move leftover Unreleased
                                             entries into it if it has no section yet
  - it didn't                             -> next patch version
"""
from __future__ import annotations

import datetime as _dt
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import changelog  # noqa: E402

VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
PYPROJECT_RE = re.compile(r'^version = "([^"]+)"', re.M)
FORMULA_RE = re.compile(r'^(  url "[^"]+", tag: ")v([^"]+)(")', re.M)
LOCK_RE = re.compile(r'(\[\[package\]\]\nname = "sysstat"\nversion = ")([^"]+)(")')
REPO_URL = "https://github.com/huulam29/SysStat"


def parse(v: str) -> tuple[int, int, int]:
    m = VERSION_RE.match(v)
    if not m:
        raise SystemExit(f"not a version (X.Y.Z): {v!r}")
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def next_version(v: str, part: str) -> str:
    major, minor, patch = parse(v)
    if part == "patch":
        return f"{major}.{minor}.{patch + 1}"
    if part == "minor":
        return f"{major}.{minor + 1}.0"
    if part == "major":
        return f"{major + 1}.0.0"
    raise SystemExit(f"unknown part {part!r}: use patch, minor or major")


def current(root: Path = ROOT) -> str:
    m = PYPROJECT_RE.search((root / "pyproject.toml").read_text())
    if not m:
        raise SystemExit("pyproject.toml has no version")
    return m.group(1)


def formula_tag(root: Path = ROOT) -> str:
    m = FORMULA_RE.search((root / "Formula" / "sysstat.rb").read_text())
    if not m:
        raise SystemExit('Formula/sysstat.rb has no `url "...", tag: "vX.Y.Z"` line')
    return m.group(2)


def plan(base: str, root: Path = ROOT) -> str:
    """What to do after a merge, given the version before it ("bump X.Y.Z" or "none")."""
    head = current(root)
    text = (root / "CHANGELOG.md").read_text()
    if head != base:
        if parse(head) <= parse(base):
            raise SystemExit(f"the merge moved the version back, from {base} to {head}")
        if f"## [{head}]" not in text:
            return f"bump {head}"  # set by hand, entries not moved yet: finish the job
        return "none"
    return f"bump {next_version(head, 'patch')}"


def bump(version: str, entry: str | None = None, date: str | None = None, root: Path = ROOT) -> str:
    """Write `version` everywhere. Returns the version's changelog notes."""
    parse(version)
    old = current(root)
    if parse(version) < parse(old) or (version == old and f"## [{version}]" in (root / "CHANGELOG.md").read_text()):
        raise SystemExit(f"{version} is not newer than {old}")
    path = root / "CHANGELOG.md"
    text = path.read_text()
    _head, body, _, _ = changelog.split(text)
    if not changelog.has_entries(body):
        if not entry:
            raise SystemExit("CHANGELOG.md: Unreleased has no entries; list the changes, or pass --entry")
        text = text.replace(changelog.UNRELEASED + "\n",
                            f"{changelog.UNRELEASED}\n\n### Changed\n\n- {entry.strip()}\n", 1)
    text, notes = changelog.release(text, version, date or _dt.date.today().isoformat(), REPO_URL)
    path.write_text(text)
    pp = root / "pyproject.toml"
    pp.write_text(PYPROJECT_RE.sub(f'version = "{version}"', pp.read_text(), count=1))
    lock = root / "uv.lock"
    if lock.exists():
        new_lock, n = LOCK_RE.subn(rf"\g<1>{version}\g<3>", lock.read_text(), count=1)
        if n != 1:
            raise SystemExit("uv.lock: could not find the sysstat package entry")
        lock.write_text(new_lock)
        if shutil.which("uv"):  # confirm the lock is still consistent (no network needed for this)
            subprocess.run(["uv", "lock", "--check", "--offline", "-q"], cwd=root, check=True)
    return notes


def set_formula(version: str, root: Path = ROOT) -> None:
    parse(version)
    p = root / "Formula" / "sysstat.rb"
    text, n = FORMULA_RE.subn(rf"\g<1>v{version}\g<3>", p.read_text(), count=1)
    if n != 1:
        raise SystemExit('Formula/sysstat.rb has no `url "...", tag: "vX.Y.Z"` line')
    p.write_text(text)


def main(argv: list[str]) -> int:
    cmd, args = (argv[0], argv[1:]) if argv else ("", [])
    if cmd == "current" and not args:
        print(current())
    elif cmd == "next" and len(args) == 1:
        print(next_version(current(), args[0]))
    elif cmd == "plan" and len(args) == 1:
        print(plan(args[0]))
    elif cmd == "bump" and args:
        entry = None
        if "--entry" in args:
            i = args.index("--entry")
            entry = args[i + 1] if i + 1 < len(args) else None
            args = args[:i] + args[i + 2:]
        if len(args) != 1:
            print(__doc__, file=sys.stderr)
            return 2
        print(bump(args[0], entry))
    elif cmd == "formula-tag" and not args:
        print(formula_tag())
    elif cmd == "set-formula" and len(args) == 1:
        set_formula(args[0])
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
