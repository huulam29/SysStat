"""Alerts tab: every notification the collector sent in the last 7 days, and every Quit / Force Quit
requested from the dashboard."""
from __future__ import annotations

import time

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import DataTable

from ..alerts import RULE_LABELS
from ..store import Store
from .common import fmt_ts, refill


class AlertsView(Vertical):
    DEFAULT_CSS = """
    AlertsView { padding: 0 1; }
    #alerts-table { height: 1fr; border: round $primary; }
    """

    def __init__(self, store: Store) -> None:
        super().__init__()
        self.store = store

    def compose(self) -> ComposeResult:
        yield DataTable(id="alerts-table", cursor_type="row", zebra_stripes=True)

    def on_mount(self) -> None:
        self.query_one(DataTable).add_columns("Time", "Rule", "Scope", "Message")
        self.load()
        self.set_interval(15, self._tick)

    def _tick(self) -> None:
        if self.is_on_screen:
            self.load()

    def on_shown(self) -> None:
        self.load()

    def load(self) -> None:
        table = self.query_one(DataTable)
        since = time.time() - 7 * 86400
        alerts = self.store.alerts(since)
        actions = self.store.process_actions(since)
        merged = [(r["ts"], f"a{r['id']}", (RULE_LABELS.get(r["rule"], r["rule"]), r["scope"], r["message"]))
                  for r in alerts]
        merged += [(r["ts"], f"q{r['id']}", (f"You: {r['action']}", r["app"], r["result"])) for r in actions]
        merged.sort(key=lambda m: m[0], reverse=True)
        refill(table, [(key, (fmt_ts(ts), *cells)) for ts, key, cells in merged])
        title = f"{len(alerts)} alerts in the last 7 days"
        if actions:
            title += f", {len(actions)} quit{'s' if len(actions) != 1 else ''} by you"
        table.border_title = title
