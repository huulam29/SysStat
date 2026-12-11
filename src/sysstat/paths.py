"""Filesystem locations used by SysStat. Each can be overridden by an env var (used by tests)."""
from __future__ import annotations

import os
from pathlib import Path

HOME = Path.home()


def config_dir() -> Path:
    return Path(os.environ.get("SYSSTAT_CONFIG_DIR", HOME / ".config" / "sysstat"))


def config_file() -> Path:
    return config_dir() / "config.toml"


def data_dir() -> Path:
    return Path(os.environ.get("SYSSTAT_DATA_DIR", HOME / "Library" / "Application Support" / "sysstat"))


def db_file() -> Path:
    return data_dir() / "history.db"


def log_dir() -> Path:
    return Path(os.environ.get("SYSSTAT_LOG_DIR", HOME / "Library" / "Logs" / "sysstat"))


AGENT_LABEL = "com.sysstat.agent"


def agent_plist() -> Path:
    return HOME / "Library" / "LaunchAgents" / f"{AGENT_LABEL}.plist"


def project_dir() -> Path:
    # src/sysstat/paths.py -> project root
    return Path(__file__).resolve().parents[2]


def launcher() -> Path:
    """The `sysstat` command used for launchd, detached starts and "Open dashboard".

    Homebrew's wrapper sets SYSSTAT_LAUNCHER to its stable opt path (/opt/homebrew/opt/sysstat/bin/
    sysstat), so the LaunchAgent keeps working after `brew upgrade` moves the versioned Cellar folder.
    A git checkout uses the launcher script in the project folder.
    """
    env = os.environ.get("SYSSTAT_LAUNCHER")
    return Path(env) if env else project_dir() / "sysstat"
