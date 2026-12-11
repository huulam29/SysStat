"""scripts/version.py: what CI does to the version after each merge, and the release bookkeeping."""
import importlib.util
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("version", ROOT / "scripts" / "version.py")
version = importlib.util.module_from_spec(spec)
spec.loader.exec_module(version)


@pytest.fixture
def repo(tmp_path):
    """A copy of the files the version lives in."""
    for name in ("pyproject.toml", "CHANGELOG.md", "uv.lock"):
        shutil.copy(ROOT / name, tmp_path / name)
    (tmp_path / "Formula").mkdir()
    shutil.copy(ROOT / "Formula" / "sysstat.rb", tmp_path / "Formula" / "sysstat.rb")
    return tmp_path


def set_unreleased(repo, body: str) -> None:
    p = repo / "CHANGELOG.md"
    head, _, older, links = version.changelog.split(p.read_text())
    p.write_text(head + "## [Unreleased]\n\n" + body + ("\n\n" if body else "") + older + "\n\n"
                 + "\n".join(links) + "\n")


def test_next_versions():
    assert version.next_version("0.2.9", "patch") == "0.2.10"
    assert version.next_version("0.2.9", "minor") == "0.3.0"
    assert version.next_version("0.2.9", "major") == "1.0.0"
    with pytest.raises(SystemExit):
        version.next_version("0.2", "patch")


def test_merge_without_a_version_change_bumps_the_patch(repo):
    v = version.current(repo)
    assert version.plan(v, repo) == f"bump {version.next_version(v, 'patch')}"


def test_merge_that_chose_its_version_is_kept(repo):
    base = version.current(repo)
    set_unreleased(repo, "### Added\n\n- Big thing.")
    version.bump(version.next_version(base, "minor"), date="2027-01-02", root=repo)  # bump-version.sh minor
    assert version.plan(base, repo) == "none"


def test_version_set_by_hand_gets_its_entries_moved(repo):
    base = version.current(repo)
    p = repo / "pyproject.toml"
    p.write_text(p.read_text().replace(f'version = "{base}"', 'version = "1.0.0"'))
    assert version.plan(base, repo) == "bump 1.0.0"


def test_version_moving_back_is_refused(repo):
    with pytest.raises(SystemExit):
        version.plan("99.0.0", repo)


def test_bump_moves_entries_and_sets_every_file(repo):
    old = version.current(repo)
    new = version.next_version(old, "patch")
    set_unreleased(repo, "### Fixed\n\n- A bug.")
    notes = version.bump(new, date="2027-01-02", root=repo)
    assert notes == "### Fixed\n\n- A bug."
    assert version.current(repo) == new
    assert f'name = "sysstat"\nversion = "{new}"' in (repo / "uv.lock").read_text()
    text = (repo / "CHANGELOG.md").read_text()
    assert text.index("## [Unreleased]") < text.index(f"## [{new}] - 2027-01-02") < text.index(f"## [{old}]")
    assert version.formula_tag(repo) != new  # the formula moves only when a version is released


def test_bump_without_entries_uses_the_pull_request_title(repo):
    new = version.next_version(version.current(repo), "patch")
    set_unreleased(repo, "")
    with pytest.raises(SystemExit):
        version.bump(new, root=repo)
    notes = version.bump(new, entry="CI: run the tests on Intel (#7)", date="2027-01-02", root=repo)
    assert notes == "### Changed\n\n- CI: run the tests on Intel (#7)"


def test_set_formula(repo):
    version.set_formula("0.9.1", repo)
    assert version.formula_tag(repo) == "0.9.1"
    formula = (repo / "Formula" / "sysstat.rb").read_text()
    assert 'url "https://github.com/huulam29/SysStat.git", tag: "v0.9.1"' in formula
