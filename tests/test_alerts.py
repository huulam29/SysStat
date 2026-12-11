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
    alerts = [t for t in range(0, 101, 5) if e.evaluate(snap(t, cpu=95), c).alerts]
    assert alerts == [30]  # then quiet: in cooldown
    # Below the threshold: the spike stays open for CLEAR_AFTER (a dip), then ends when it first dropped.
    assert not e.evaluate(snap(105, cpu=20), c).spikes
    assert not e.evaluate(snap(110, cpu=20), c).spikes
    res = e.evaluate(snap(115, cpu=20), c)
    assert [(s.action, s.ts) for s in res.spikes] == [("close", 105)]
    alerts = [t for t in range(120, 731, 5) if e.evaluate(snap(t, cpu=95), c).alerts]
    assert alerts == [630]  # cooldown (600 s after the first alert) passed


def test_short_dip_keeps_one_spike():
    e, c = Engine(), cfg()
    for t in range(0, 41, 5):
        e.evaluate(snap(t, cpu=95), c)
    e.evaluate(snap(45, cpu=80), c)  # one sample just below
    res = e.evaluate(snap(50, cpu=95), c)
    assert [s.action for s in res.spikes] == ["update"]


def test_sleep_ends_spikes_at_last_sample():
    e, c = Engine(), cfg()
    for t in range(0, 41, 5):
        e.evaluate(snap(t, cpu=95), c)
    res = e.evaluate(snap(8 * 3600, cpu=95), c)  # woke up 8 hours later, still busy
    actions = [(s.action, s.ts) for s in res.spikes]
    assert ("close", 40) in actions  # the old spike ends where measuring stopped
    assert not any(a == "open" for a, _ in actions)  # a new one needs its own sustained breach


def test_unattributed_cpu_never_triggers_app_rules():
    from sysstat.collector import OTHER_APP

    e, c = Engine(), cfg()
    c.alerts.app_cpu.duration = 0
    res = e.evaluate(snap(0, apps=[AppUsage(OTHER_APP, 400.0, 0, 0)]), c)
    assert not [a for a in res.alerts if a.rule == "app_cpu"]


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
    # App quits: its spike closes (after the CLEAR_AFTER grace).
    rest = [AppUsage("Chrome", 5.0, 6 * GB, 20)]
    e.evaluate(snap(35, apps=rest), c)
    res = e.evaluate(snap(45, apps=rest), c)
    assert ("close", "yes") in {(s.action, s.scope) for s in res.spikes}


def test_notifications_off():
    e, c = Engine(), cfg()
    c.alerts.notifications = False
    c.alerts.cpu.duration = 0
    res = e.evaluate(snap(0, cpu=99), c)
    assert not res.alerts and res.spikes
