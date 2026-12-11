import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("changelog", ROOT / "scripts" / "changelog.py")
changelog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(changelog)

REPO = "https://github.com/o/r"
DOC = """# Changelog

Intro.

## [Unreleased]

### Added

- New thing.

[Unreleased]: https://github.com/o/r/commits/main
"""


def test_first_release():
    new, notes = changelog.release(DOC, "0.1.0", "2026-12-11", REPO)
    assert notes == "### Added\n\n- New thing."
    assert "## [Unreleased]\n\n## [0.1.0] - 2026-12-11\n\n### Added\n\n- New thing." in new
    assert "[Unreleased]: https://github.com/o/r/compare/v0.1.0...HEAD" in new
    assert "[0.1.0]: https://github.com/o/r/releases/tag/v0.1.0" in new
    assert "commits/main" not in new
    _, body, _, _ = changelog.split(new)
    assert not changelog.has_entries(body)  # new Unreleased starts empty


def test_second_release_links_compare_and_keeps_history():
    first, _ = changelog.release(DOC, "0.1.0", "2026-12-11", REPO)
    second_doc = first.replace("## [Unreleased]\n", "## [Unreleased]\n\n### Fixed\n\n- A bug.\n", 1)
    new, notes = changelog.release(second_doc, "0.2.0", "2027-01-05", REPO)
    assert notes == "### Fixed\n\n- A bug."
    assert new.index("## [0.2.0]") < new.index("## [0.1.0]")
    assert "[0.2.0]: https://github.com/o/r/compare/v0.1.0...v0.2.0" in new
    assert "[0.1.0]: https://github.com/o/r/releases/tag/v0.1.0" in new
    assert new.count("[Unreleased]:") == 1


def test_refuses_empty_or_duplicate():
    empty = DOC.replace("### Added\n\n- New thing.\n", "")
    with pytest.raises(SystemExit):
        changelog.release(empty, "0.1.0", "2026-12-11", REPO)
    released, _ = changelog.release(DOC, "0.1.0", "2026-12-11", REPO)
    again = released.replace("## [Unreleased]\n", "## [Unreleased]\n\n- More.\n", 1)
    with pytest.raises(SystemExit):
        changelog.release(again, "0.1.0", "2026-12-12", REPO)


def test_project_changelog_is_well_formed():
    changelog.split((ROOT / "CHANGELOG.md").read_text())
