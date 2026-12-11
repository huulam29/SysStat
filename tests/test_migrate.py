import fcntl

from spike_log import migrate


class Recorder:
    def __init__(self):
        self.launchctl_calls = []
        self.login_enabled = 0

    def launchctl(self, *args):
        self.launchctl_calls.append(args)

    def enable_login(self):
        self.login_enabled += 1
        return True, "spike-log now starts at login, and is running in the menu bar."


def _run(home, rec, **kw):
    return migrate.run(home=home, launchctl=rec.launchctl, enable_login=rec.enable_login, **kw)


def _old_install(home, login_item=True):
    for old, _new in migrate.folder_pairs(home):
        old.mkdir(parents=True)
        (old / "kept.txt").write_text(old.name)
    (home / ".config" / "sysstat" / "config.toml").write_text("[alerts]\n")
    (home / "Library" / "Application Support" / "sysstat" / "history.db").write_bytes(b"db")
    if login_item:
        migrate.old_agent_plist(home).parent.mkdir(parents=True)
        migrate.old_agent_plist(home).write_text("<plist/>")


def test_nothing_to_do_touches_nothing(tmp_path):
    rec = Recorder()
    assert _run(tmp_path, rec) == []
    assert rec.launchctl_calls == [] and rec.login_enabled == 0


def test_tests_and_overrides_never_migrate_the_real_home():
    assert migrate.run() == [], "ran although SPIKE_LOG_*_DIR overrides are set"


def test_moves_settings_history_logs_and_the_login_item(tmp_path):
    _old_install(tmp_path)
    rec = Recorder()
    done = _run(tmp_path, rec)
    for old, new in migrate.folder_pairs(tmp_path):
        assert not old.exists() and (new / "kept.txt").exists(), f"{old} not moved"
    assert (tmp_path / ".config" / "spike-log" / "config.toml").read_text() == "[alerts]\n"
    assert (tmp_path / "Library" / "Application Support" / "spike-log" / "history.db").read_bytes() == b"db"
    assert not migrate.old_agent_plist(tmp_path).exists()
    assert rec.launchctl_calls[0][0] == "bootout" and rec.launchctl_calls[0][1].endswith("/com.sysstat.agent")
    assert rec.login_enabled == 1, "start at login was on, so it must stay on"
    assert len(done) == 5
    assert _run(tmp_path, Recorder()) == [], "a second run has nothing left to do"


def test_without_login_item_login_stays_off(tmp_path):
    _old_install(tmp_path, login_item=False)
    rec = Recorder()
    _run(tmp_path, rec)
    assert rec.launchctl_calls == [] and rec.login_enabled == 0
    assert (tmp_path / "Library" / "Logs" / "spike-log" / "kept.txt").exists()


def test_never_overwrites_existing_new_folders(tmp_path):
    _old_install(tmp_path, login_item=False)
    new_config = tmp_path / ".config" / "spike-log"
    new_config.mkdir()
    (new_config / "config.toml").write_text("new\n")
    _run(tmp_path, Recorder())
    assert (new_config / "config.toml").read_text() == "new\n"
    assert (tmp_path / ".config" / "sysstat" / "config.toml").exists(), "old settings deleted"


def test_running_old_daemon_keeps_its_history_in_place(tmp_path):
    _old_install(tmp_path, login_item=False)
    old_data = tmp_path / "Library" / "Application Support" / "sysstat"
    with open(old_data / "daemon.lock", "a+") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        done = _run(tmp_path, Recorder(), old_daemon_timeout=0.2)
    assert old_data.exists() and not (tmp_path / "Library" / "Application Support" / "spike-log").exists()
    assert "still running" in done[-1]
