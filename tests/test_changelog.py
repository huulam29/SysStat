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


def test_notes_of_a_prepared_version():
    first, _ = changelog.release(DOC, "0.1.0", "2026-12-11", REPO)
    second_doc = first.replace("## [Unreleased]\n", "## [Unreleased]\n\n### Fixed\n\n- A bug.\n", 1)
    second, _ = changelog.release(second_doc, "0.2.0", "2027-01-05", REPO)
    assert changelog.section(second, "0.2.0") == "### Fixed\n\n- A bug."
    assert changelog.section(second, "0.1.0") == "### Added\n\n- New thing."
    assert changelog.section(second, "0.3.0") is None


def test_repository_changelog_lists_versions_newest_first():
    import re

    text = (ROOT / "CHANGELOG.md").read_text()
    versions = re.findall(r"^## \[(\d+)\.(\d+)\.(\d+)\]", text, re.M)
    assert versions, "CHANGELOG.md has no version sections"
    as_tuples = [tuple(map(int, v)) for v in versions]
    assert as_tuples == sorted(as_tuples, reverse=True)
    assert text.index("## [Unreleased]") < text.index("## [{}.{}.{}]".format(*versions[0]))
    # The newest version is the one the package declares.
    pyproject = (ROOT / "pyproject.toml").read_text()
    declared = re.search(r'^version = "([^"]+)"', pyproject, re.M).group(1)
    assert declared == ".".join(versions[0])
    assert all(changelog.section(text, ".".join(v)) for v in versions)


def test_formula_installs_a_released_version():
    """The formula names the last released tag; it moves only when CI releases a version."""
    import re

    version = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(), re.M).group(1)
    formula = (ROOT / "Formula" / "sysstat.rb").read_text()
    m = re.search(r'^  url "([^"]+)", tag: "v(\d+)\.(\d+)\.(\d+)"$', formula, re.M)
    assert m, "the formula should download a git tag"
    assert m.group(1) == "https://github.com/huulam29/SysStat.git"
    released = tuple(map(int, m.group(2, 3, 4)))
    assert released <= tuple(map(int, version.split(".")))
    assert changelog.section((ROOT / "CHANGELOG.md").read_text(), ".".join(map(str, released)))
    assert "sha256" not in formula  # a tag needs no checksum, so nothing to fill in after a release
