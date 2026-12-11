import re
import sqlite3
import time
import uuid

import psutil
import pytest

from sysstat import proccontrol
from sysstat.collector import OTHER_APP, SELF_APP
from sysstat.store import Store, record_process_action


def test_main_executable():
    assert proccontrol.is_main_executable("/Applications/Safari.app/Contents/MacOS/Safari")
    assert not proccontrol.is_main_executable(
        "/Applications/Google Chrome.app/Contents/Frameworks/Google Chrome Framework.framework/Versions/1/"
        "Helpers/Google Chrome Helper.app/Contents/MacOS/Google Chrome Helper")
    assert not proccontrol.is_main_executable("/Applications/Foo.app/Contents/Resources/tool")
    assert not proccontrol.is_main_executable("/bin/sleep")
    assert not proccontrol.is_main_executable(None)


def test_refusals():
    for app in (SELF_APP, OTHER_APP, "loginwindow", "WindowServer", "Finder"):
        plan = proccontrol.plan(app)
        assert plan.refusal and not plan.procs, app
        with pytest.raises(ValueError, match=re.escape(plan.refusal)):
            proccontrol.request_quit(plan)
    assert "no longer running" in proccontrol.plan(f"no-such-app-{uuid.uuid4().hex}").refusal


def test_refuses_what_runs_the_dashboard():
    parent = psutil.Process().parent()
    group = proccontrol.app_name(parent.exe(), parent.name())
    assert "running this dashboard" in proccontrol.plan(group).refusal


def test_quit_plain_processes(sleeper):
    a, b = sleeper(), sleeper()
    plan = proccontrol.plan(sleeper.name)
    assert plan.refusal is None
    assert {p.pid for p in plan.own} == {a.pid, b.pid} and not plan.mains and not plan.others
    assert "SIGTERM to 2 processes" in proccontrol.request_quit(plan)
    assert proccontrol.wait_gone(plan, 5) == []
    assert a.wait(5) == -15 and b.wait(5) == -15


def test_force_quit_when_quit_is_ignored(sleeper):
    p = sleeper(ignore_term=True)
    plan = proccontrol.plan(sleeper.name)
    proccontrol.request_quit(plan)
    left = proccontrol.wait_gone(plan, 1.0)
    assert [x.pid for x in left] == [p.pid] and p.poll() is None  # still running: Force Quit is offered
    assert proccontrol.force_quit(plan) == 1
    assert p.wait(5) == -9
    assert proccontrol.alive(plan) == []


def test_reused_pid_is_never_signalled(sleeper):
    p = sleeper()
    real = proccontrol.plan(sleeper.name).own[0]
    stale = proccontrol.Proc(real.pid, real.started - 100, real.name, real.command, True, False)
    plan = proccontrol.Plan(sleeper.name, [stale])
    assert proccontrol.alive(plan) == []
    assert proccontrol.force_quit(plan) == 0
    time.sleep(0.2)
    assert p.poll() is None  # the process now at that pid was left alone


def test_actions_are_recorded_and_pruned(tmp_path):
    st = Store(tmp_path / "h.db")
    now = time.time()
    record_process_action(st.path, "Foo", "quit", [1, 2], "asked the app to quit; ended", ts=now)
    record_process_action(st.path, "Old", "force quit", [3], "SIGKILL to 1; ended", ts=now - 9 * 86400)
    view = Store(st.path, readonly=True)
    rows = view.process_actions(now - 7 * 86400)
    assert [(r["app"], r["action"], r["pids"]) for r in rows] == [("Foo", "quit", "[1, 2]")]
    st.prune(7, now=now)
    assert [r["app"] for r in view.process_actions(0)] == ["Foo"]


def test_actions_on_a_database_from_before_schema_2(tmp_path):
    path = tmp_path / "old.db"
    sqlite3.connect(path).close()  # no process_actions table
    view = Store(path, readonly=True)
    assert view.process_actions(0) == []
    record_process_action(path, "Foo", "quit", [1], "ended")  # the dashboard creates the table
    assert len(view.process_actions(0)) == 1
