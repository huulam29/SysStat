import time

import pytest

from spike_log import cards


def test_stack_frames_top_right_newest_first():
    frames = cards.stack_frames((0, 0, 1440, 875), [100, 80], width=360, margin=12, gap=8)
    assert frames[0] == (1440 - 360 - 12, 875 - 12 - 100, 360, 100)
    assert frames[1] == (1068, 875 - 12 - 100 - 8 - 80, 360, 80)


@pytest.fixture
def stack():
    appkit = pytest.importorskip("AppKit")
    if not appkit.NSScreen.screens():
        pytest.skip("no screen")
    app = appkit.NSApplication.sharedApplication()
    app.setActivationPolicy_(appkit.NSApplicationActivationPolicyAccessory)
    opened = []
    c = cards.Cards(lambda: opened.append(1))
    c.opened = opened
    yield c
    c.dismiss_all()


def _buttons(panel):
    from AppKit import NSButton

    return {v.title(): v for v in panel.contentView().subviews() if isinstance(v, NSButton)}


def test_cards_stay_stack_and_merge_repeats(stack):
    now = time.time()
    stack.show(("cpu", "system"), "High CPU", "CPU 92%", now)
    stack.show(("memory", "system"), "High memory", "Memory 95%", now)
    stack.show(("cpu", "system"), "High CPU", "CPU 97%", now + 600)
    assert stack.count() == 2
    top = stack._cards[0]["panel"]
    assert top.isVisible()
    texts = [v.stringValue() for v in top.contentView().subviews() if hasattr(v, "stringValue")]
    assert "High CPU (2×)" in texts and "CPU 97%" in texts
    a, b = (c["panel"].frame() for c in stack._cards)
    assert a.origin.y > b.origin.y, "newest on top"
    for i in range(6):
        stack.show(("app_cpu", f"App{i}"), "App using a lot of CPU", "x", now)
    assert stack.count() == cards.MAX_CARDS


def test_long_message_wraps_into_a_taller_card(stack):
    stack.show(("a", "1"), "Short", "One line.", 0)
    stack.show(("a", "2"), "Long", "word " * 80, 0)
    long_h, short_h = (c["panel"].frame().size.height for c in stack._cards)
    assert long_h > short_h + 40


def test_buttons_dismiss_and_open_dashboard(stack):
    stack.show(("cpu", "system"), "High CPU", "CPU 92%", 0)
    stack.show(("memory", "system"), "High memory", "Memory 95%", 0)
    _buttons(stack._cards[0]["panel"])["Dismiss"].performClick_(None)
    assert stack.count() == 1 and stack._cards[0]["key"] == ("cpu", "system")
    panel = stack._cards[0]["panel"]
    _buttons(panel)["Open dashboard"].performClick_(None)
    assert stack.count() == 0 and stack.opened == [1] and not panel.isVisible()


def test_close_button_closes_only_its_card(stack):
    stack.show(("cpu", "system"), "High CPU", "CPU 92%", 0)
    stack.show(("memory", "system"), "High memory", "Memory 95%", 0)
    panel = stack._cards[0]["panel"]
    close = next(v for v in panel.contentView().subviews() if v.identifier() == "close")
    frame = close.frame()
    assert frame.origin.x + frame.size.width <= cards.WIDTH - cards.CARD_PADDING + 0.5, "inside the card"
    assert frame.origin.y + frame.size.height > panel.frame().size.height - 2 * cards.CARD_PADDING, "at the top"
    assert close.toolTip() == "Close"
    close.performClick_(None)
    assert stack.count() == 1 and stack._cards[0]["key"] == ("cpu", "system")
    assert not panel.isVisible() and stack.opened == []


def test_monitor_uses_its_alert_sink():
    from spike_log.daemon import Monitor

    m = Monitor()
    assert m.alert_sink.__func__ is Monitor.alert_sink
    m.close()
