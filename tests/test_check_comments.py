"""scripts/check_comments.py: what counts as a comment, and that the repository has none (D-001)."""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_comments", ROOT / "scripts" / "check_comments.py")
check = importlib.util.module_from_spec(spec)
sys.modules["check_comments"] = check
spec.loader.exec_module(check)


def py_findings(tmp_path, source: str) -> list[str]:
    path = tmp_path / "sample.py"
    path.write_text(source)
    return [f.text for f in check.python_findings(path)]


def other_findings(tmp_path, name: str, source: str) -> list[str]:
    path = tmp_path / name
    path.write_text(source)
    return [f.text for f in check.other_findings(path)]


@pytest.mark.parametrize("comment", [
    "# noqa", "# noqa: S608", "# noqa: N802, S101", "# type: ignore[attr-defined]", "# pragma: no cover",
    "# fmt: off", "# shellcheck disable=SC2086", "# D-014", "# see D-014", "# see ARCHITECTURE.md §3a",
    "# DECISIONS.md", "# https://github.com/huulam29/spike-log/issues/7", "# P3", "# see PRINCIPLES.md",
    "# see docs/guides/releasing.md", "# see docs/ARCHITECTURE.md §3a",
])
def test_pragmas_and_short_references_are_allowed(comment):
    assert check.allowed(comment, line=5)


@pytest.mark.parametrize("comment", [
    "# seconds", "# noqa: S608 (built from fixed names)", "# D-014 because the database may be locked",
    "# see the daemon", "# TODO: tidy this", "# P3 keeps alerts", "# see notes",
    "#", "# see https://example.com/" + "x" * 60,
])
def test_explanations_are_not_allowed(comment):
    assert not check.allowed(comment, line=5)


def test_shebang_only_on_the_first_line():
    assert check.allowed("#!/usr/bin/env python3", line=1)
    assert not check.allowed("#!/usr/bin/env python3", line=2)


def test_python_comments_and_docstrings(tmp_path):
    source = '''"""One line is fine."""
x = "# not a comment"
y = 1  # trailing explanation


def f():
    """Two lines
    are not."""
    # full-line explanation
    return x  # noqa: F821
'''
    assert py_findings(tmp_path, source) == ["# trailing explanation", "# full-line explanation",
                                            "multi-line docstring"]


def test_shell_hashes_that_are_not_comments(tmp_path):
    source = 'n=$#\nlen=${#name}\necho "# heading" \'#x\'\nurl=a#b\necho hi # explain\n'
    assert other_findings(tmp_path, "run.sh", source) == ["# explain"]


def test_toml_and_ruby_comments_need_no_space_before(tmp_path):
    assert other_findings(tmp_path, "pyproject.toml", 'ignore = [\n    "S101",# why\n]\n') == ["# why"]
    ruby = 'puts "#{name}"\nurl "x", tag: "v1" # why\n'
    assert other_findings(tmp_path, "f.rb", ruby) == ["# why"]


def test_repository_has_no_comments(capsys):
    assert check.main([]) == 0, capsys.readouterr().out
