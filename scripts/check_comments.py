#!/usr/bin/env python3
"""Fail on comments and multi-line docstrings outside the allowed forms (AGENTS.md, D-001)."""
from __future__ import annotations

import ast
import io
import os
import re
import sys
import tokenize
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY_GLOBS = ("src/**/*.py", "tests/**/*.py", "scripts/**/*.py")
OTHER_GLOBS = ("*.sh", "scripts/*.sh", "spike-log", ".github/workflows/*.yml", "Formula/*.rb", "pyproject.toml")
MAX_REFERENCE = 60

PRAGMA = re.compile(
    r"#\s*(noqa(:\s*[A-Z]+[0-9]+(\s*,\s*[A-Z]+[0-9]+)*)?|type:\s*\S.*|pragma:\s*\S.*|fmt:\s*(on|off|skip)"
    r"|shellcheck\s+(disable|source|shell)=\S+)\s*$"
)
REFERENCE = re.compile(
    r"#\s*(see\s+)?(D-\d{3}|P\d{1,2}|(docs/(guides/)?)?(ARCHITECTURE|DECISIONS|PRINCIPLES|README|AGENTS|[a-z]+)\.md"
    r"(\s+§[\w.-]+)?|https://\S+)\s*$"
)


@dataclass(frozen=True)
class Finding:
    path: Path
    line: int
    text: str

    def __str__(self) -> str:
        return f"{self.path.relative_to(ROOT)}:{self.line}: {self.text}"

    def annotation(self) -> str:
        return (f"::error file={self.path.relative_to(ROOT)},line={self.line},title=Comment::"
                f"{self.text} (move the explanation to DECISIONS.md; see D-001)")


def allowed(comment: str, line: int) -> bool:
    comment = comment.strip()
    if line == 1 and comment.startswith("#!"):
        return True
    if PRAGMA.fullmatch(comment):
        return True
    return len(comment) <= MAX_REFERENCE and bool(REFERENCE.fullmatch(comment))


def python_findings(path: Path) -> list[Finding]:
    source = path.read_text()
    found = [
        Finding(path, tok.start[0], tok.string)
        for tok in tokenize.generate_tokens(io.StringIO(source).readline)
        if tok.type == tokenize.COMMENT and not allowed(tok.string, tok.start[0])
    ]
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            doc = ast.get_docstring(node, clean=False)
            if doc and "\n" in doc.strip():
                found.append(Finding(path, node.body[0].lineno, "multi-line docstring"))
    return found


def comment_start(line: str, needs_space_before: bool = True) -> int | None:
    quote = None
    for i, ch in enumerate(line):
        if quote:
            if ch == "\\":
                continue
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
        elif (ch == "#" and line[i + 1 : i + 2] != "{"
              and (not needs_space_before or i == 0 or line[i - 1].isspace())):
            return i
    return None


def other_findings(path: Path) -> list[Finding]:
    found = []
    needs_space_before = path.suffix not in (".toml", ".rb")
    for n, line in enumerate(path.read_text().splitlines(), 1):
        start = comment_start(line, needs_space_before)
        if start is not None and not allowed(line[start:], n):
            found.append(Finding(path, n, line[start:].strip()))
    return found


def files(globs: tuple[str, ...]) -> list[Path]:
    return sorted({p for g in globs for p in ROOT.glob(g) if p.is_file()})


def main(argv: list[str]) -> int:
    findings = [f for p in files(PY_GLOBS) for f in python_findings(p)]
    findings += [f for p in files(OTHER_GLOBS) for f in other_findings(p)]
    in_github_actions = os.environ.get("GITHUB_ACTIONS") == "true"
    for f in findings:
        print(f.annotation() if in_github_actions else f)
    if findings:
        print(f"{len(findings)} comment(s) to remove: explain decisions in DECISIONS.md or ARCHITECTURE.md "
              "and leave at most a short reference such as `# D-012`.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
