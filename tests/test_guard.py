import threading

import pytest

from spike_log import guard
from spike_log.guard import Guard, Trip

MB = 1024**2
LIGHT = 50 * MB


def _run_at(g: Guard, percent: float, seconds: float, start: tuple[float, float], step: float = 5.0):
    """Feed readings at `percent` CPU for `seconds`; returns the first trip and the (time, cpu) reached."""
    t, cpu = start
    end = t + seconds
    while t < end:
        t += step
        cpu += percent / 100 * step
        trip = g.check(cpu, LIGHT, now=t)
        if trip is not None:
            return trip, (t, cpu)
    return None, (t, cpu)


def test_memory_over_the_limit_trips_at_once():
    trip = Guard().check(0.0, (guard.MEMORY_LIMIT_MB + 1) * MB, now=0.0)
    assert trip is not None and trip.reason == "memory"
    assert Guard().check(0.0, LIGHT, now=0.0) is None


def test_nothing_is_decided_before_a_full_window():
    g = Guard()
    trip, _ = _run_at(g, 90.0, guard.CPU_WINDOW_SECONDS - 10, (0.0, 0.0))
    assert trip is None and g.slowdown == 1 and g.cpu_percent is None


def test_too_much_cpu_slows_down_step_by_step_then_trips():
    g = Guard()
    pos = (0.0, 0.0)
    steps = []
    for _ in range(4):
        trip, pos = _run_at(g, 20.0, guard.CPU_WINDOW_SECONDS + 5, pos)
        steps.append(g.slowdown)
        if trip is not None:
            break
    assert steps == [2, 4, 8, 8]
    assert trip is not None and trip.reason == "cpu"


def test_light_use_never_slows_down():
    g = Guard()
    trip, _ = _run_at(g, 0.5, 3600, (0.0, 0.0))
    assert trip is None and g.slowdown == 1


def test_calm_for_ten_minutes_speeds_up_again():
    g = Guard()
    _, pos = _run_at(g, 20.0, guard.CPU_WINDOW_SECONDS + 5, (0.0, 0.0))
    assert g.slowdown == 2
    _, pos = _run_at(g, 0.5, guard.CALM_SECONDS / 2, pos)
    assert g.slowdown == 2, "not before ten calm minutes"
    _, pos = _run_at(g, 0.5, guard.CALM_SECONDS, pos)
    assert g.slowdown == 1


def test_a_thread_that_stops_beating_is_a_stall():
    g = Guard()
    g.beat("monitor thread", 5.0, now=0.0)
    g.beat("menu bar", 15.0, now=0.0)
    assert g.stalled(now=guard.STALL_SECONDS - 1) is None
    g.beat("menu bar", 15.0, now=guard.STALL_SECONDS)
    trip = g.stalled(now=guard.STALL_SECONDS + 1)
    assert trip is not None and trip.reason == "stall" and "monitor thread" in trip.detail


def test_a_long_interval_is_not_a_stall():
    g = Guard()
    hourly = 3600.0
    g.beat("monitor thread", hourly, now=0.0)
    assert g.stalled(now=hourly + 60) is None
    assert g.stalled(now=3 * hourly + 1) is not None


def test_watchdog_reports_a_stall_and_saves_the_stacks():
    from spike_log import paths

    g = Guard()
    g.beat("monitor thread", 5.0, now=-guard.STALL_SECONDS - 10)
    pinged, tripped = [], threading.Event()
    trips: list[Trip] = []

    def on_trip(t):
        trips.append(t)
        tripped.set()

    w = guard.Watchdog(g, on_trip, ping=lambda: pinged.append(1), every=0.01)
    w.start()
    assert tripped.wait(5)
    w.join(5)
    assert trips[0].reason == "stall" and pinged
    assert "Thread" in (paths.log_dir() / "stall-threads.txt").read_text()


def test_watchdog_stays_quiet_while_threads_beat():
    g = Guard()
    g.beat("monitor thread", 5.0)
    trips: list[Trip] = []
    w = guard.Watchdog(g, trips.append, every=0.01)
    w.start()
    threading.Event().wait(0.2)
    w.stop_event.set()
    w.join(5)
    assert not trips and not w.is_alive()


def test_three_stops_in_an_hour_stay_stopped():
    hour = 3600
    assert guard.record_trip(Trip("cpu", "a"), now=0.0)
    assert guard.record_trip(Trip("cpu", "b"), now=600.0)
    assert not guard.record_trip(Trip("cpu", "c"), now=1200.0)
    assert guard.record_trip(Trip("cpu", "d"), now=1200.0 + 2 * hour), "older stops no longer count"
    assert [t.detail for t in guard.load_trips()] == ["a", "b", "c", "d"]


def test_trip_history_is_capped():
    for i in range(guard.KEEP_TRIPS + 5):
        guard.record_trip(Trip("memory", str(i)), now=i * 86400.0)
    trips = guard.load_trips()
    assert len(trips) == guard.KEEP_TRIPS and trips[-1].detail == str(guard.KEEP_TRIPS + 4)


@pytest.mark.parametrize("content", ["", "not json", '{"trips": [{"reason": 1}]}', "[]"])
def test_a_damaged_trip_file_is_ignored(content):
    guard.trips_file().parent.mkdir(parents=True, exist_ok=True)
    guard.trips_file().write_text(content)
    assert guard.load_trips() == []
    assert guard.record_trip(Trip("cpu", "x"), now=0.0)


def test_last_stop_is_shown_for_a_week():
    guard.record_trip(Trip("memory", "it used 250 MB of memory (limit 200 MB)"), now=1_000_000.0)
    line = guard.last_trip_line(now=1_000_000.0 + 3600)
    assert line is not None and line.startswith("Stopped itself:") and "250 MB" in line
    assert guard.last_trip_line(now=1_000_000.0 + 8 * 86400) is None


def test_status_command_shows_the_last_self_stop(capsys):
    from spike_log import cli

    guard.record_trip(Trip("stall", "the monitor thread has not responded for 320 s"))
    assert cli.status() == 0
    assert "Stopped itself:" in capsys.readouterr().out
