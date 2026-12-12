import time

from helpers import snap
from spike_log import config
from spike_log.store import Store
from spike_log.tui.app import SpikeLogApp
from spike_log.tui.history import Chart, HistoryView


def seeded_store(tmp_path):
    st = Store(tmp_path / "h.db")
    now = time.time()
    for i in range(200):
        st.add_snapshot(snap(now - 3600 + i * 18, cpu=20 + (i % 50)), top_n=5)
    sid = st.open_spike("cpu", "system", now - 600, 92, [{"app": "Xcode", "cpu": 300, "rss": 1, "kind": "cpu"}])
    st.close_spike(sid, now - 500)
    st.add_alert(now - 560, "cpu", "system", 92, 85, "CPU 92% (limit 85%). Top: Xcode 300%")
    for i in range(100):
        st.add_self_sample(now - 3000 + i * 30, 7.5 if i == 50 else 0.3, 48 * 2**20, 0.5, 100 * 2**20)
    return st


async def test_tabs_render(tmp_path):
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(1.5)
        assert app.query_one("#live-apps").row_count > 0
        await pilot.press("2")
        await pilot.pause()
        hv = app.query_one(HistoryView)
        assert len(hv.points) == 200
        assert app.query_one("#spikes").row_count == 1
        assert app.query_one("#rank-cpu").row_count == 2
        app.query_one(Chart).focus()
        await pilot.press("left", "left")
        assert hv.cursor == 197
        assert "Top CPU" in str(app.query_one("#hist-detail").render())
        summary = str(app.query_one("#self-summary").render())
        assert "peak 7.50%" in summary and "48 MB" in summary
        await pilot.press("3")
        await pilot.pause()
        assert app.query_one("#alerts-table").row_count == 1


async def test_settings_save(tmp_path):
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 60)) as pilot:
        await pilot.press("4")
        await pilot.pause()
        app.query_one("#cpu-threshold").value = "70"
        app.query_one("#save").press()
        await pilot.pause()
        assert config.load().alerts.cpu.threshold == 70
        app.query_one("#cpu-duration").value = "abc"
        app.query_one("#save").press()
        await pilot.pause()
        assert "Not saved" in str(app.query_one("#settings-msg").render())


async def test_menubar_tab(tmp_path, monkeypatch):
    from spike_log import control
    from spike_log.tui import menubar

    state = {"running": False, "login": True}
    calls = []

    def fake_status():
        return control.Status(state["running"], 123 if state["running"] else None, None, state["login"],
                              state["running"])

    def fake_start():
        calls.append("start")
        state["running"] = True
        return True, "Started spike-log in the menu bar."

    monkeypatch.setattr(menubar.control, "status", fake_status)
    monkeypatch.setattr(menubar.control, "start", fake_start)
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(150, 50)) as pilot:
        await pilot.press("5")
        await pilot.pause()
        status = str(app.query_one("#mb-status").render())
        assert "Not running" in status
        assert app.query_one("#mb-stop").disabled and not app.query_one("#mb-start").disabled
        assert app.query_one("#mb-login").value is True
        await pilot.click("#mb-start")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert calls == ["start"]
        assert "Running" in str(app.query_one("#mb-status").render())
        assert "Started" in str(app.query_one("#mb-msg").render())


async def test_menubar_tab_shows_the_last_self_stop(tmp_path, monkeypatch):
    from spike_log import control, guard
    from spike_log.tui import menubar

    guard.record_trip(guard.Trip("memory", "it used 250 MB of memory (limit 200 MB)"))
    monkeypatch.setattr(menubar.control, "status", lambda: control.Status(False, None, None, False, False))
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(150, 50)) as pilot:
        await pilot.press("5")
        await pilot.pause()
        usage = str(app.query_one("#mb-usage").render())
        assert "Stopped itself" in usage and "250 MB" in usage


async def test_enter_opens_app_history(tmp_path):
    from spike_log.tui.app_history import AppHistoryScreen

    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(150, 50)) as pilot:
        await pilot.pause(1.5)
        table = app.query_one("#live-apps")
        table.focus()
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, AppHistoryScreen)
        await pilot.press("escape")
        await pilot.pause()
        await pilot.press("2")
        await pilot.pause()
        from textual.widgets import TabbedContent
        app.query_one("#hist-tabs", TabbedContent).active = "tab-rank-cpu"
        await pilot.pause()
        app.query_one("#rank-cpu").focus()
        await pilot.press("enter")
        await pilot.pause()
        scr = app.screen
        assert isinstance(scr, AppHistoryScreen) and scr.app_name == "Safari"
        summary = str(scr.query_one("#ah-summary").render())
        assert "peak 5.0%" in summary and "Active in 100%" in summary
        scr.query_one("#ah-range").value = 3600
        await pilot.pause()
        assert scr.range == 3600
        await pilot.press("3")
        await pilot.pause()
        assert not isinstance(app.screen, AppHistoryScreen)
        assert app.query_one(TabbedContent).active == "alerts"


MB = 1024**2


async def test_details_at_a_zoomed_out_peak_name_the_peak_apps(tmp_path):
    from spike_log.collector import AppUsage

    st = Store(tmp_path / "h.db")
    st.db.execute("PRAGMA synchronous=OFF")
    now = time.time()
    rows_in_24h_at_30s = 2880
    n = rows_in_24h_at_30s
    peak_row_inside_a_bucket = int(200 * n / 400) + 1
    peak_row = peak_row_inside_a_bucket
    for i in range(n):
        ts = now - 86400 + 15 + i * 30
        if i == peak_row:
            apps = [AppUsage("Culprit", 700.0, 100 * MB, 1), AppUsage("Bystander", 5.0, 100 * MB, 1)]
            st.add_snapshot(snap(ts, cpu=99, apps=apps), top_n=5)
        else:
            st.add_snapshot(snap(ts, cpu=10, apps=[AppUsage("Bystander", 5.0, 100 * MB, 1)]), top_n=5)
    app = SpikeLogApp(store=st)
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.press("2")
        await pilot.pause()
        hv = app.query_one(HistoryView)
        i = max(range(len(hv.points)), key=lambda k: hv.points[k][1])
        hv.cursor = i
        hv.move_cursor(0)
        text = str(app.query_one("#hist-detail").render())
        assert "CPU 99%" in text and "Culprit" in text


async def test_refresh_keeps_the_selected_spike(tmp_path):
    st = Store(tmp_path / "h.db")
    now = time.time()
    for i in range(5):
        st.add_snapshot(snap(now - 3000 + i * 600), top_n=5)
        sid = st.open_spike("cpu", "system", now - 3000 + i * 600, 90 + i,
                            [{"app": f"App{i}", "cpu": 100, "rss": 1, "kind": "cpu"}])
        st.close_spike(sid, now - 2900 + i * 600)
    app = SpikeLogApp(store=st)
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.press("2")
        await pilot.pause()
        table = app.query_one("#spikes")
        table.focus()
        await pilot.press("down", "down", "down")
        await pilot.pause()
        assert table.cursor_row == 3 and "App1" in str(app.query_one("#hist-detail").render())
        sid = st.open_spike("cpu", "system", now - 60, 99,
                            [{"app": "New", "cpu": 100, "rss": 1, "kind": "cpu"}])
        app.query_one(HistoryView).load()
        await pilot.pause()
        assert table.cursor_row == 4, "the same spike, one row lower"
        assert "App1" in str(app.query_one("#hist-detail").render())


async def test_time_cursor_stays_on_its_moment(tmp_path, monkeypatch):
    from spike_log.tui import history

    st = Store(tmp_path / "h.db")
    now = time.time()
    for i in range(120):
        st.add_snapshot(snap(now - 3600 + 15 + i * 30), top_n=5)
    app = SpikeLogApp(store=st)
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.press("2")
        await pilot.pause()
        hv = app.query_one(HistoryView)
        app.query_one("#hist-range").value = 3600
        await pilot.pause()
        hv.move_cursor(-(len(hv.points) - 1 - 60))
        ts0 = hv.points[hv.cursor][0]
        for i in range(10):
            st.add_snapshot(snap(now + 15 + i * 30), top_n=5)
        monkeypatch.setattr(history.time, "time", lambda: now + 300)
        hv.load()
        await pilot.pause()
        assert hv.points[hv.cursor][0] == ts0


async def test_alerts_tab_keeps_position_on_refresh(tmp_path):
    from spike_log.tui.alerts_view import AlertsView

    st = Store(tmp_path / "h.db")
    now = time.time()
    for i in range(200):
        st.add_alert(now - 600 - i * 60, "cpu", "system", 90, 85, f"alert {i}")
    app = SpikeLogApp(store=st)
    async with app.run_test(size=(160, 40)) as pilot:
        await pilot.press("3")
        await pilot.pause()
        table = app.query_one("#alerts-table")
        table.focus()
        for _ in range(60):
            await pilot.press("down")
        await pilot.pause()
        scroll = table.scroll_y
        assert table.cursor_row == 60 and scroll > 0
        app.query_one(AlertsView).load()
        await pilot.pause()
        assert table.cursor_row == 60 and table.scroll_y == scroll
        st.add_alert(now, "cpu", "system", 95, 85, "newest")
        app.query_one(AlertsView).load()
        await pilot.pause()
        await pilot.pause()
        assert table.cursor_row == 61, "still on the same alert"
        assert "alert 60" in str(table.get_row_at(table.cursor_row))


async def test_live_selection_follows_the_app(tmp_path):
    from spike_log.collector import AppUsage
    from spike_log.tui.app_history import AppHistoryScreen
    from spike_log.tui.live import LiveView

    first = snap(1, apps=[AppUsage("Alpha", 50.0, 100 * MB, 1), AppUsage("Beta", 10.0, 100 * MB, 1)])
    second = snap(2, apps=[AppUsage("Alpha", 5.0, 100 * MB, 1), AppUsage("Beta", 60.0, 100 * MB, 1)])
    current = {"snap": first}
    app = SpikeLogApp(store=Store(tmp_path / "h.db"))
    async with app.run_test(size=(160, 50)) as pilot:
        lv = app.query_one(LiveView)
        lv.collector.sample = lambda: current["snap"]
        lv.refresh_data()
        table = app.query_one("#live-apps")
        table.focus()
        await pilot.pause()
        assert lv._shown[table.cursor_row][0] == "Alpha"
        current["snap"] = second
        lv.refresh_data()
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, AppHistoryScreen) and app.screen.app_name == "Alpha"


async def test_settings_rejects_out_of_range_and_reloads_hand_edits(tmp_path):
    import os

    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 60)) as pilot:
        await pilot.press("4")
        await pilot.pause()
        app.query_one("#live_interval").value = "0"
        app.query_one("#save").press()
        await pilot.pause()
        assert "Not saved" in str(app.query_one("#settings-msg").render())
        from spike_log import paths

        p = paths.config_file()
        cfg = config.load()
        cfg.alerts.cpu.threshold = 42
        config.save(cfg)
        os.utime(p, (1, 1))
        await pilot.press("1", "4")
        await pilot.pause()
        assert app.query_one("#cpu-threshold").value == "42"


async def test_versions_are_shown_and_a_stale_menu_bar_app_is_flagged(tmp_path, monkeypatch):
    from spike_log import __version__, control
    from spike_log.tui import menubar

    running = {"version": "0.1.0"}
    monkeypatch.setattr(menubar.control, "status",
                        lambda: control.Status(True, 123, None, False, False, running["version"]))
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(150, 50)) as pilot:
        assert f"v{__version__}" in app.sub_title
        await pilot.press("5")
        await pilot.pause()
        status = str(app.query_one("#mb-status").render())
        assert "version 0.1.0" in status and "Stop, then Start" in status
        running["version"] = __version__
        app.query_one(menubar.MenuBarView).refresh_status()
        await pilot.pause()
        assert "Stop, then Start" not in str(app.query_one("#mb-status").render())


async def _until(pilot, cond, limit: float = 15.0) -> None:
    deadline = time.monotonic() + limit
    while not cond():
        screen = pilot.app.screen
        assert time.monotonic() < deadline, (
            f"timed out on {screen!r}, stage={getattr(screen, 'stage', None)!r}")
        await pilot.pause(0.05)


def _cancel_focused(app) -> bool:
    """Textual moves focus on the next turn of the event loop, after the dialog has changed stage."""
    return app.focused is not None and app.focused.id == "cancel"


async def _press(pilot, selector: str) -> None:
    """Press a dialog button directly instead of clicking its position (D-041)."""
    await pilot.pause()
    pilot.app.screen.query_one(selector).press()
    await pilot.pause()


async def test_quit_dialog_confirms_then_quits_and_records(tmp_path, sleeper):
    from spike_log.tui.quit_dialog import QuitDialog

    proc = sleeper()
    store = seeded_store(tmp_path)
    app = SpikeLogApp(store=store)
    async with app.run_test(size=(160, 50)) as pilot:
        app.open_quit_dialog(sleeper.name, "CPU 0.0%")
        await _until(pilot, lambda: isinstance(app.screen, QuitDialog) and app.screen.stage == "confirm"
                     and _cancel_focused(app))
        text = str(app.screen.query_one("#quit-text").render())
        assert str(proc.pid) in text and "SIGTERM" in text
        await pilot.press("escape")
        await _until(pilot, lambda: not isinstance(app.screen, QuitDialog))
        assert proc.poll() is None

        app.open_quit_dialog(sleeper.name)
        await _until(pilot, lambda: isinstance(app.screen, QuitDialog) and app.screen.stage == "confirm")
        await _press(pilot, "#go")
        await _until(pilot, lambda: not isinstance(app.screen, QuitDialog))
        assert proc.wait(5) == -15
        rows = store.process_actions(0)
        assert [(r["app"], r["action"]) for r in rows] == [(sleeper.name, "quit")]
        assert rows[0]["result"].endswith("ended")

        await pilot.press("3")
        await pilot.pause()
        table = app.query_one("#alerts-table")
        assert any(table.get_row_at(i)[1] == "You: quit" for i in range(table.row_count))
        assert "1 quit by you" in table.border_title


async def test_quit_dialog_offers_force_quit(tmp_path, sleeper, monkeypatch):
    from spike_log.tui import quit_dialog

    monkeypatch.setattr(quit_dialog, "GRACE_SECONDS", 0.5)
    proc = sleeper(ignore_term=True)
    store = seeded_store(tmp_path)
    app = SpikeLogApp(store=store)
    async with app.run_test(size=(160, 50)) as pilot:
        app.open_quit_dialog(sleeper.name)
        await _until(pilot, lambda: isinstance(app.screen, quit_dialog.QuitDialog) and app.screen.stage == "confirm")
        await _press(pilot, "#go")
        await _until(pilot, lambda: getattr(app.screen, "stage", None) == "force" and _cancel_focused(app))
        assert proc.poll() is None
        assert "Unsaved work will be lost" in str(app.screen.query_one("#quit-text").render())
        await _press(pilot, "#go")
        await _until(pilot, lambda: not isinstance(app.screen, quit_dialog.QuitDialog))
        assert proc.wait(5) == -9
        assert [r["action"] for r in store.process_actions(0)] == ["force quit", "quit"]


async def test_quit_dialog_refuses_protected_apps(tmp_path):
    from spike_log.tui.quit_dialog import QuitDialog

    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 50)) as pilot:
        app.open_quit_dialog("loginwindow")
        await _until(pilot, lambda: isinstance(app.screen, QuitDialog) and app.screen.stage == "done")
        assert "logs you out" in str(app.screen.query_one("#quit-text").render())
        assert not app.screen.query_one("#go").display
        await pilot.press("enter")
        await _until(pilot, lambda: not isinstance(app.screen, QuitDialog))


async def test_app_history_screen_has_a_kill_button(tmp_path, sleeper):
    from spike_log.tui.app_history import AppHistoryScreen
    from spike_log.tui.live import LiveView
    from spike_log.tui.quit_dialog import QuitDialog

    assert any(b.description == "Kill-it" for b in LiveView.BINDINGS)
    proc = sleeper()
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 50)) as pilot:
        app.open_app_history(sleeper.name)
        await _until(pilot, lambda: isinstance(app.screen, AppHistoryScreen) and app.screen.query("#ah-kill"))
        await pilot.pause()
        button = app.screen.query_one("#ah-kill")
        assert str(button.label) == "Kill-it" and not button.can_focus
        await pilot.click("#ah-kill")
        await _until(pilot, lambda: isinstance(app.screen, QuitDialog) and app.screen.stage == "confirm"
                     and _cancel_focused(app))
        assert app.screen.app_name == sleeper.name
        await pilot.press("escape")
        await _until(pilot, lambda: isinstance(app.screen, AppHistoryScreen))
        await pilot.press("k")
        await _until(pilot, lambda: isinstance(app.screen, QuitDialog))
        await pilot.press("escape")
        await pilot.pause()
        assert proc.poll() is None


async def test_live_table_marks_the_sort_column(tmp_path):
    from spike_log.tui.live import LiveView

    app = SpikeLogApp(store=Store(tmp_path / "h.db"))
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(1.5)
        table = app.query_one("#live-apps")

        def header() -> str:
            return "".join(seg.text for seg in table.render_line(0))

        assert app.query_one(LiveView).sort_by == "cpu"
        assert "CPU % ▼" in header() and "Memory ▼" not in header()
        table.focus()
        await pilot.press("s")
        await pilot.pause()
        assert "Memory ▼" in header() and "CPU % ▼" not in header()
        await pilot.press("s")
        await pilot.pause()
        assert "CPU % ▼" in header() and "Memory ▼" not in header()


async def test_live_table_shows_owner_and_hides_root(tmp_path):
    from spike_log.collector import AppUsage
    from spike_log.tui.live import LiveView

    owned = [AppUsage("Safari", 20.0, 100 * MB, 3, owner="me"),
             AppUsage("launchd", 10.0, 50 * MB, 1, owner="root"),
             AppUsage("Safari", 5.0, 10 * MB, 1, owner="root")]
    app = SpikeLogApp(store=Store(tmp_path / "h.db"))
    async with app.run_test(size=(160, 50)) as pilot:
        lv = app.query_one(LiveView)
        lv.collector.sample = lambda: snap(1, by_owner=owned)
        lv.refresh_data()
        await pilot.pause()
        table = app.query_one("#live-apps")
        assert "Owner" in "".join(seg.text for seg in table.render_line(0))
        assert [r[:2] for r in lv._shown] == [("Safari", "me"), ("launchd", "root"), ("Safari", "root")]
        table.focus()
        await _until(pilot, lambda: table.has_focus)
        await pilot.press("r")
        await _until(pilot, lambda: table.row_count == 1)
        assert [r[:2] for r in lv._shown] == [("Safari", "me")], "root's rows still listed"
        assert "root hidden" in str(table.border_title)
        await pilot.press("r")
        await _until(pilot, lambda: table.row_count == 3)
