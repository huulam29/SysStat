from helpers import GB, snap

from sysstat.alerts import Engine
from sysstat.collector import AppUsage
from sysstat.config import Config


def cfg():
    c = Config()
    c.alerts.cpu.threshold = 85
    c.alerts.cpu.duration = 30
    c.alerts.cpu.cooldown = 600
    return c


def test_cpu_alert_needs_sustained_breach():
    e, c = Engine(), cfg()
    assert not e.evaluate(snap(0, cpu=95), c).alerts
    assert not e.evaluate(snap(20, cpu=95), c).alerts
    res = e.evaluate(snap(30, cpu=95), c)
    assert [a.rule for a in res.alerts] == ["cpu"]
    assert res.spikes[0].action == "open" and res.spikes[0].ts == 0


def test_dip_resets_sustain_timer():
    e, c = Engine(), cfg()
    e.evaluate(snap(0, cpu=95), c)
    e.evaluate(snap(20, cpu=50), c)
    assert not e.evaluate(snap(35, cpu=95), c).alerts
    assert e.evaluate(snap(65, cpu=95), c).alerts


def test_cooldown_and_spike_close():
    e, c = Engine(), cfg()
    for t in range(0, 31, 5):
        e.evaluate(snap(t, cpu=95), c)
    assert not e.evaluate(snap(100, cpu=99), c).alerts  # in cooldown
    res = e.evaluate(snap(105, cpu=20), c)
    assert [s.action for s in res.spikes] == ["close"]
    for t in range(700, 731, 5):
        res = e.evaluate(snap(t, cpu=95), c)
    assert res.alerts  # cooldown passed


def test_spike_update_reports_new_peak_only():
    e, c = Engine(), cfg()
    e.evaluate(snap(0, cpu=90), c)
    e.evaluate(snap(30, cpu=90), c)
    up = e.evaluate(snap(35, cpu=97), c).spikes[0]
    assert up.action == "update" and up.new_peak and up.top_apps
    same = e.evaluate(snap(40, cpu=92), c).spikes[0]
    assert not same.new_peak and same.top_apps is None


def test_pause_suppresses_alerts_but_records_spikes():
    e, c = Engine(), cfg()
    e.paused_until = float("inf")
    e.evaluate(snap(0, cpu=95), c)
    res = e.evaluate(snap(30, cpu=95), c)
    assert not res.alerts and res.spikes


def test_memory_pressure_critical():
    e, c = Engine(), cfg()
    c.alerts.memory.duration = 0
    res = e.evaluate(snap(0, mem=60, pressure=4), c)
    assert [a.rule for a in res.alerts] == ["memory"]
    assert "pressure critical" in res.alerts[0].message


def test_disk_free_immediate():
    e, c = Engine(), cfg()
    res = e.evaluate(snap(0, disk_free_pct=5), c)
    assert [(a.rule, a.scope) for a in res.alerts] == [("disk_free", "Macintosh HD")]


def test_per_app_cpu_and_memory():
    e, c = Engine(), cfg()
    c.alerts.app_cpu.duration = 10
    apps = [AppUsage("yes", 99.0, 1024, 1), AppUsage("Chrome", 5.0, 6 * GB, 20)]
    e.evaluate(snap(0, apps=apps), c)
    res = e.evaluate(snap(30, apps=apps), c)
    got = {(a.rule, a.scope) for a in res.alerts}
    assert got == {("app_cpu", "yes"), ("app_memory_gb", "Chrome")}
    # App quits: its spike closes.
    res = e.evaluate(snap(35, apps=[AppUsage("Chrome", 5.0, 6 * GB, 20)]), c)
    assert ("close", "yes") in {(s.action, s.scope) for s in res.spikes}


def test_notifications_off():
    e, c = Engine(), cfg()
    c.alerts.notifications = False
    c.alerts.cpu.duration = 0
    res = e.evaluate(snap(0, cpu=99), c)
    assert not res.alerts and res.spikes
