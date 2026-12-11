"""Alert cards: alerts that stay on screen until dismissed.

macOS shows `osascript` notifications as banners from "Script Editor" that vanish after about five
seconds, and an unsigned script can't ask for the persistent "Alerts" style. So the menu bar app
draws its own cards: small floating panels at the top right of the main screen, newest on top, that
stay until "Dismiss" (or "Open dashboard") is clicked. They don't take focus from the app you are
using. A repeat of the same alert (same rule and scope) updates its card instead of adding another.

Everything here runs on the AppKit main thread; the monitor thread hands alerts over with
`PyObjCTools.AppHelper.callAfter`.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable

log = logging.getLogger(__name__)

WIDTH = 360.0
MARGIN = 12.0  # from the screen's right and top edges (below the menu bar)
GAP = 8.0  # between cards
PAD = 14.0  # inside a card
MAX_CARDS = 4  # beyond this the oldest card closes; it stays in the menu's Recent alerts


def stack_frames(visible: tuple[float, float, float, float], heights: list[float],
                 width: float = WIDTH, margin: float = MARGIN, gap: float = GAP) -> list[tuple]:
    """Frames (x, y, w, h) for cards stacked down from the top right of `visible` (AppKit
    coordinates: origin at the bottom left), first card on top."""
    vx, vy, vw, vh = visible
    x = vx + vw - width - margin
    top = vy + vh - margin
    out = []
    for h in heights:
        out.append((x, top - h, width, h))
        top -= h + gap
    return out


def _when(ts: float) -> str:
    return time.strftime("%H:%M:%S", time.localtime(ts))


_TARGET: list = []


def _target_class():
    """The buttons' target. An Objective-C class can be defined only once per process."""
    if not _TARGET:
        from AppKit import NSObject

        class SysStatCardTarget(NSObject):
            owner = None  # the Cards instance

            def dismiss_(self, sender):
                self.owner._close_panel_of(sender)

            def openDashboard_(self, sender):  # noqa: N802 (Objective-C selector name)
                self.owner._close_panel_of(sender)
                try:
                    self.owner._open_dashboard()
                except Exception:
                    log.exception("Could not open the dashboard")

        _TARGET.append(SysStatCardTarget)
    return _TARGET[0]


class Cards:
    """The cards on screen. `open_dashboard` is called by the card's button."""

    def __init__(self, open_dashboard: Callable[[], None]) -> None:
        self._open_dashboard = open_dashboard
        self._cards: list[dict] = []  # newest first: {"key", "panel", "count"}
        self._target = _target_class().alloc().init()
        self._target.owner = self

    # -- public ---------------------------------------------------------------------------------

    def show(self, key: tuple, title: str, message: str, ts: float) -> None:
        old = next((c for c in self._cards if c["key"] == key), None)
        count = 1
        if old is not None:
            count = old["count"] + 1
            self._cards.remove(old)
            old["panel"].orderOut_(None)
        if count > 1:
            title = f"{title} ({count}×)"
        panel = self._build(title, message, ts)
        self._cards.insert(0, {"key": key, "panel": panel, "count": count})
        for extra in self._cards[MAX_CARDS:]:
            extra["panel"].orderOut_(None)
        del self._cards[MAX_CARDS:]
        self._layout()
        panel.orderFrontRegardless()

    def dismiss_all(self) -> None:
        for c in self._cards:
            c["panel"].orderOut_(None)
        self._cards.clear()

    def count(self) -> int:
        return len(self._cards)

    # -- internals ------------------------------------------------------------------------------

    def _close_panel_of(self, sender) -> None:
        win = sender.window()
        for c in self._cards:
            if c["panel"] == win:
                c["panel"].orderOut_(None)
                self._cards.remove(c)
                break
        self._layout()

    def _layout(self) -> None:
        from AppKit import NSScreen

        screens = NSScreen.screens()
        if not screens:
            return
        vis = screens[0].visibleFrame()  # the screen with the menu bar
        heights = [c["panel"].frame().size.height for c in self._cards]
        frames = stack_frames((vis.origin.x, vis.origin.y, vis.size.width, vis.size.height), heights)
        for c, (x, y, w, h) in zip(self._cards, frames, strict=True):
            c["panel"].setFrame_display_(((x, y), (w, h)), True)

    def _build(self, title: str, message: str, ts: float):
        from AppKit import (
            NSBackingStoreBuffered,
            NSBezelStyleRounded,
            NSButton,
            NSColor,
            NSFont,
            NSImage,
            NSImageView,
            NSLineBreakByWordWrapping,
            NSPanel,
            NSTextField,
            NSVisualEffectView,
        )

        borderless, nonactivating = 0, 1 << 7
        all_spaces, stationary, fullscreen_aux = 1 << 0, 1 << 4, 1 << 8
        icon = 20.0
        text_x = PAD + icon + 10
        text_w = WIDTH - text_x - PAD

        def label(text: str, font, color=None, wrap: bool = False):
            f = NSTextField.labelWithString_(text)
            f.setFont_(font)
            if color is not None:
                f.setTextColor_(color)
            if wrap:
                f.setLineBreakMode_(NSLineBreakByWordWrapping)
                f.setUsesSingleLineMode_(False)
                f.cell().setWraps_(True)
                f.setMaximumNumberOfLines_(0)
                f.setPreferredMaxLayoutWidth_(text_w)
            f.setSelectable_(True)  # so the text can be copied
            return f

        title_f = label(title, NSFont.boldSystemFontOfSize_(13))
        when_f = label(_when(ts), NSFont.systemFontOfSize_(11), NSColor.secondaryLabelColor())
        msg_f = label(message, NSFont.systemFontOfSize_(12), wrap=True)
        msg_h = msg_f.cell().cellSizeForBounds_(((0, 0), (text_w, 10_000))).height
        title_h, button_h = 18.0, 24.0
        height = PAD + title_h + 6 + msg_h + 12 + button_h + PAD

        panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            ((0, 0), (WIDTH, height)), borderless | nonactivating, NSBackingStoreBuffered, False)
        panel.setCollectionBehavior_(all_spaces | stationary | fullscreen_aux)
        panel.setHidesOnDeactivate_(False)
        panel.setReleasedWhenClosed_(False)
        panel.setOpaque_(False)
        panel.setBackgroundColor_(NSColor.clearColor())
        panel.setHasShadow_(True)
        panel.setFloatingPanel_(True)  # above normal windows, below menus and system UI
        panel.setBecomesKeyOnlyIfNeeded_(True)

        bg = NSVisualEffectView.alloc().initWithFrame_(((0, 0), (WIDTH, height)))
        bg.setMaterial_(6)  # NSVisualEffectMaterialPopover: follows light and dark mode
        bg.setBlendingMode_(0)  # behind window
        bg.setState_(1)  # always active, even though the app isn't
        bg.setWantsLayer_(True)
        bg.layer().setCornerRadius_(12.0)
        bg.layer().setMasksToBounds_(True)
        panel.setContentView_(bg)

        y_top = height - PAD
        img = NSImage.imageWithSystemSymbolName_accessibilityDescription_("exclamationmark.triangle.fill", "Alert")
        if img is not None:
            iv = NSImageView.alloc().initWithFrame_(((PAD, y_top - icon), (icon, icon)))
            iv.setImage_(img)
            iv.setContentTintColor_(NSColor.systemOrangeColor())
            bg.addSubview_(iv)
        when_w = 64.0
        title_f.setFrame_(((text_x, y_top - title_h), (text_w - when_w, title_h)))
        when_f.setFrame_(((WIDTH - PAD - when_w, y_top - title_h), (when_w, title_h)))
        when_f.setAlignment_(2)  # right
        msg_f.setFrame_(((text_x, y_top - title_h - 6 - msg_h), (text_w, msg_h)))
        for v in (title_f, when_f, msg_f):
            bg.addSubview_(v)

        def button(text: str, action: str, x_right: float, default: bool = False):
            b = NSButton.buttonWithTitle_target_action_(text, self._target, action)
            b.setBezelStyle_(NSBezelStyleRounded)
            b.sizeToFit()
            w = b.frame().size.width
            b.setFrame_(((x_right - w, PAD), (w, button_h)))
            if default:
                b.setKeyEquivalent_("\r")
            bg.addSubview_(b)
            return w

        w = button("Dismiss", "dismiss:", WIDTH - PAD, default=True)
        button("Open dashboard", "openDashboard:", WIDTH - PAD - w - 8)
        return panel
