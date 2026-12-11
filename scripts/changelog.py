#!/usr/bin/env python3
"""Keep CHANGELOG.md in step with releases. Used by scripts/bump-version.sh and by CI's release job.

  changelog.py check                       exit 1 if Unreleased has no entries
  changelog.py notes X.Y.Z                 print X.Y.Z's section (exit 1 if there is none), for a
                                           version whose section was written in its pull request
  changelog.py release X.Y.Z YYYY-MM-DD    move Unreleased into a dated X.Y.Z section,
                                           add a new empty Unreleased, update the links,
                                           and print the version's notes (for the tag)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

UNRELEASED = "## [Unreleased]"
LINK_RE = re.compile(r"^\[[^\]]+\]: \S+$")


def split(text: str) -> tuple[str, str, str, list[str]]:
    """(head before Unreleased, Unreleased body, older sections, link lines)."""
    if UNRELEASED not in text:
        raise SystemExit(f"CHANGELOG.md has no '{UNRELEASED}' heading")
    head, rest = text.split(UNRELEASED, 1)
    lines = rest.splitlines()
    links = [ln for ln in lines if LINK_RE.match(ln)]
    lines = [ln for ln in lines if not LINK_RE.match(ln)]
    body_lines, older_lines, in_older = [], [], False
    for ln in lines:
        if ln.startswith("## [") and not in_older:
            in_older = True
        (older_lines if in_older else body_lines).append(ln)
    return head, "\n".join(body_lines).strip("\n"), "\n".join(older_lines).strip("\n"), links


def has_entries(body: str) -> bool:
    return any(ln.lstrip().startswith(("- ", "* ")) for ln in body.splitlines())


def release(text: str, version: str, date: str, repo_url: str) -> tuple[str, str]:
    head, body, older, links = split(text)
    if not has_entries(body):
        raise SystemExit("CHANGELOG.md: Unreleased has no entries; add what changed first")
    if f"## [{version}]" in older:
        raise SystemExit(f"CHANGELOG.md already has a section for {version}")
    prev = re.search(r"^## \[(\d+\.\d+\.\d+)\]", older, re.M)
    links = [ln for ln in links if not ln.startswith(("[Unreleased]:", f"[{version}]:"))]
    new_links = [f"[Unreleased]: {repo_url}/compare/v{version}...HEAD"]
    if prev:
        new_links.append(f"[{version}]: {repo_url}/compare/v{prev.group(1)}...v{version}")
    else:
        new_links.append(f"[{version}]: {repo_url}/releases/tag/v{version}")
    parts = [head.rstrip("\n") + "\n", UNRELEASED, "", f"## [{version}] - {date}", "", body]
    if older:
        parts += ["", older]
    parts += ["", *new_links, *links]
    return "\n".join(parts) + "\n", body


def section(text: str, version: str) -> str | None:
    """The body of an existing X.Y.Z section, or None."""
    _, _, older, _ = split(text)
    m = re.search(rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)", older, re.M | re.S)
    return m.group(1).strip("\n") if m and has_entries(m.group(1)) else None


def main(argv: list[str]) -> int:
    path = Path(__file__).resolve().parents[1] / "CHANGELOG.md"
    text = path.read_text()
    if argv[:1] == ["check"]:
        return 0 if has_entries(split(text)[1]) else 1
    if len(argv) == 2 and argv[0] == "notes":
        body = section(text, argv[1])
        if body is None:
            return 1
        print(body)
        return 0
    if len(argv) == 4 and argv[0] == "release":
        new, notes = release(text, argv[1], argv[2], argv[3].rstrip("/"))
        path.write_text(new)
        print(notes)
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
