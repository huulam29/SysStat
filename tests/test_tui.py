import time

from helpers import snap

from sysstat import config
from sysstat.store import Store
from sysstat.tui.app import SysStatApp
from sysstat.tui.history import Chart, HistoryView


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
    app = SysStatApp(store=seeded_store(tmp_path))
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
    app = SysStatApp(store=seeded_store(tmp_path))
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
    from sysstat import control
    from sysstat.tui import menubar

    state = {"running": False, "login": True}
    calls = []

    def fake_status():
        return control.Status(state["running"], 123 if state["running"] else None, None, state["login"],
                              state["running"])

    def fake_start():
        calls.append("start")
        state["running"] = True
        return True, "Started SysStat in the menu bar."

    monkeypatch.setattr(menubar.control, "status", fake_status)
    monkeypatch.setattr(menubar.control, "start", fake_start)
    app = SysStatApp(store=seeded_store(tmp_path))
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


async def test_enter_opens_app_history(tmp_path):
    from sysstat.tui.app_history import AppHistoryScreen

    app = SysStatApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(150, 50)) as pilot:
        await pilot.pause(1.5)
        table = app.query_one("#live-apps")
        table.focus()
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, AppHistoryScreen)
        await pilot.press("escape")
        await pilot.pause()
        # From the History ranking: Safari is in every seeded record.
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
        await pilot.press("3")  # tab keys work from the app screen too
        await pilot.pause()
        assert not isinstance(app.screen, AppHistoryScreen)
        assert app.query_one(TabbedContent).active == "alerts"
