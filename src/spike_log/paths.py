"""Filesystem locations used by spike-log. Each can be overridden by an env var (used by tests)."""
from __future__ import annotations

import os
from pathlib import Path

HOME = Path.home()


def config_dir() -> Path:
    return Path(os.environ.get("SPIKE_LOG_CONFIG_DIR", HOME / ".config" / "spike-log"))


def config_file() -> Path:
    return config_dir() / "config.toml"


def data_dir() -> Path:
    return Path(os.environ.get("SPIKE_LOG_DATA_DIR", HOME / "Library" / "Application Support" / "spike-log"))


def db_file() -> Path:
    return data_dir() / "history.db"


def log_dir() -> Path:
    return Path(os.environ.get("SPIKE_LOG_LOG_DIR", HOME / "Library" / "Logs" / "spike-log"))


AGENT_LABEL = "com.spike-log.agent"


def agent_plist() -> Path:
    return HOME / "Library" / "LaunchAgents" / f"{AGENT_LABEL}.plist"


def project_dir() -> Path:
    return Path(__file__).resolve().parents[2]


def launcher() -> Path:
    """The `spike-log` command used for launchd, detached starts and Open dashboard (D-035)."""
    env = os.environ.get("SPIKE_LOG_LAUNCHER")
    return Path(env) if env else project_dir() / "spike-log"
