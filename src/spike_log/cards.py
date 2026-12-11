"""Alert cards: alerts that stay on screen until dismissed (D-023)."""
from __future__ import annotations

import logging
import time
from collections.abc import Callable

log = logging.getLogger(__name__)

WIDTH = 360.0
SCREEN_MARGIN = 12.0
CARD_GAP = 8.0
CARD_PADDING = 14.0
CLOSE_SIZE = 16.0
MAX_CARDS = 4


def stack_frames(visible: tuple[float, float, float, float], heights: list[float],
                 width: float = WIDTH, margin: float = SCREEN_MARGIN, gap: float = CARD_GAP) -> list[tuple]:
    """Frames (x, y, w, h) for cards stacked down from the top right of `visible`, first on top."""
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

        class SpikeLogCardTarget(NSObject):
            owner = None

            def dismiss_(self, sender):
                self.owner._close_panel_of(sender)

            def openDashboard_(self, sender):  # noqa: N802
                self.owner._close_panel_of(sender)
                try:
                    self.owner._open_dashboard()
                except Exception:
                    log.exception("Could not open the dashboard")

        _TARGET.append(SpikeLogCardTarget)
    return _TARGET[0]


class Cards:
    """The cards on screen. `open_dashboard` is called by the card's button."""

    def __init__(self, open_dashboard: Callable[[], None]) -> None:
        self._open_dashboard = open_dashboard
        self._cards: list[dict] = []
        self._target = _target_class().alloc().init()
        self._target.owner = self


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
        vis = screens[0].visibleFrame()
        heights = [c["panel"].frame().size.height for c in self._cards]
        frames = stack_frames((vis.origin.x, vis.origin.y, vis.size.width, vis.size.height), heights)
        for c, (x, y, w, h) in zip(self._cards, frames, strict=True):
            c["panel"].setFrame_display_(((x, y), (w, h)), True)

    def _close_button(self, x: float, y: float):
        """The close button at the card's top right; closes the card like Dismiss."""
        from AppKit import NSButton, NSColor, NSImage

        img = NSImage.imageWithSystemSymbolName_accessibilityDescription_("xmark.circle.fill", "Close")
        if img is None:
            b = NSButton.buttonWithTitle_target_action_("×", self._target, "dismiss:")
        else:
            b = NSButton.buttonWithImage_target_action_(img, self._target, "dismiss:")
        b.setBordered_(False)
        b.setContentTintColor_(NSColor.secondaryLabelColor())
        b.setIdentifier_("close")
        b.setToolTip_("Close")
        b.setAccessibilityLabel_("Close")
        b.setFrame_(((x, y), (CLOSE_SIZE, CLOSE_SIZE)))
        return b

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
        text_x = CARD_PADDING + icon + 10
        text_w = WIDTH - text_x - CARD_PADDING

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
            f.setSelectable_(True)
            return f

        title_f = label(title, NSFont.boldSystemFontOfSize_(13))
        when_f = label(_when(ts), NSFont.systemFontOfSize_(11), NSColor.secondaryLabelColor())
        msg_f = label(message, NSFont.systemFontOfSize_(12), wrap=True)
        msg_h = msg_f.cell().cellSizeForBounds_(((0, 0), (text_w, 10_000))).height
        title_h, button_h = 18.0, 24.0
        height = CARD_PADDING + title_h + 6 + msg_h + 12 + button_h + CARD_PADDING

        panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            ((0, 0), (WIDTH, height)), borderless | nonactivating, NSBackingStoreBuffered, False)
        panel.setCollectionBehavior_(all_spaces | stationary | fullscreen_aux)
        panel.setHidesOnDeactivate_(False)
        panel.setReleasedWhenClosed_(False)
        panel.setOpaque_(False)
        panel.setBackgroundColor_(NSColor.clearColor())
        panel.setHasShadow_(True)
        panel.setFloatingPanel_(True)
        panel.setBecomesKeyOnlyIfNeeded_(True)

        bg = NSVisualEffectView.alloc().initWithFrame_(((0, 0), (WIDTH, height)))
        bg.setMaterial_(6)
        bg.setBlendingMode_(0)
        bg.setState_(1)
        bg.setWantsLayer_(True)
        bg.layer().setCornerRadius_(12.0)
        bg.layer().setMasksToBounds_(True)
        panel.setContentView_(bg)

        y_top = height - CARD_PADDING
        img = NSImage.imageWithSystemSymbolName_accessibilityDescription_("exclamationmark.triangle.fill", "Alert")
        if img is not None:
            iv = NSImageView.alloc().initWithFrame_(((CARD_PADDING, y_top - icon), (icon, icon)))
            iv.setImage_(img)
            iv.setContentTintColor_(NSColor.systemOrangeColor())
            bg.addSubview_(iv)
        when_w = 64.0
        close_x = WIDTH - CARD_PADDING - CLOSE_SIZE
        when_right = close_x - 6
        title_f.setFrame_(((text_x, y_top - title_h), (when_right - when_w - text_x, title_h)))
        when_f.setFrame_(((when_right - when_w, y_top - title_h), (when_w, title_h)))
        when_f.setAlignment_(2)
        msg_f.setFrame_(((text_x, y_top - title_h - 6 - msg_h), (text_w, msg_h)))
        for v in (title_f, when_f, msg_f):
            bg.addSubview_(v)
        bg.addSubview_(self._close_button(close_x, y_top - (title_h + CLOSE_SIZE) / 2))

        def button(text: str, action: str, x_right: float, default: bool = False):
            b = NSButton.buttonWithTitle_target_action_(text, self._target, action)
            b.setBezelStyle_(NSBezelStyleRounded)
            b.sizeToFit()
            w = b.frame().size.width
            b.setFrame_(((x_right - w, CARD_PADDING), (w, button_h)))
            if default:
                b.setKeyEquivalent_("\r")
            bg.addSubview_(b)
            return w

        w = button("Dismiss", "dismiss:", WIDTH - CARD_PADDING, default=True)
        button("Open dashboard", "openDashboard:", WIDTH - CARD_PADDING - w - 8)
        return panel
