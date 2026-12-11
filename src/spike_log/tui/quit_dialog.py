"""Confirm-then-quit dialog for one app (D-034)."""
from __future__ import annotations

from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Static

from .. import proccontrol
from ..store import record_process_action

GRACE_SECONDS = 5.0
SHOW_PROCS = 6


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'es' if word.endswith('s') else 's'}" if n != 1 else f"1 {word}"


class QuitDialog(ModalScreen[str | None]):
    """Dismisses with a one-line outcome for a notification, or None if nothing was done."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    DEFAULT_CSS = """
    QuitDialog { align: center middle; }
    #quit-box { width: 76; height: auto; max-height: 90%; border: thick $warning; background: $surface;
                padding: 1 2; }
    #quit-text { height: auto; }
    #quit-buttons { height: auto; margin-top: 1; align-horizontal: right; }
    #quit-buttons Button { margin-left: 2; }
    """

    def __init__(self, app_name: str, usage: str | None = None) -> None:
        super().__init__()
        self.app_name = app_name
        self.usage = usage
        self.plan: proccontrol.Plan | None = None
        self.stage = "lookup"

    def compose(self) -> ComposeResult:
        with Vertical(id="quit-box"):
            yield Static(f"Looking up the processes of [b]{self.app_name}[/]…", id="quit-text")
            with Horizontal(id="quit-buttons"):
                yield Button("Cancel", id="cancel", variant="primary")
                yield Button("Quit", id="go", variant="warning", disabled=True)

    def on_mount(self) -> None:
        self.query_one("#quit-box").border_title = f"Quit {self.app_name}"
        self.query_one("#cancel", Button).focus()
        self._lookup()

    @work(thread=True, exclusive=True)
    def _lookup(self) -> None:
        plan = proccontrol.plan(self.app_name)
        self.app.call_from_thread(self._show_plan, plan)

    def _show_plan(self, plan: proccontrol.Plan) -> None:
        self.plan = plan
        text = self.query_one("#quit-text", Static)
        go = self.query_one("#go", Button)
        if plan.refusal:
            self.stage = "done"
            text.update(f"[b]{self.app_name}[/] can't be quit from spike-log.\n\n{plan.refusal}")
            go.display = False
            self.query_one("#cancel", Button).label = "Close"
            return
        self.stage = "confirm"
        own = plan.own
        lines = [f"Quit [b]{self.app_name}[/]?" + (f"  [dim]{self.usage}[/]" if self.usage else ""), ""]
        if plan.mains:
            lines.append(f"spike-log asks the app to quit, as ⌘Q does: it may ask you to save changes, "
                         f"and it closes its own helpers ({_plural(len(own), 'process')} in all).")
        else:
            lines.append(f"spike-log asks {_plural(len(own), 'process')} to stop (SIGTERM). "
                         "Each can clean up before it exits.")
        lines += ["", "[b]Processes[/]"]
        for p in own[:SHOW_PROCS]:
            lines.append(f"  {p.pid:>6}  {p.command[:60]}")
        if len(own) > SHOW_PROCS:
            lines.append(f"  … and {len(own) - SHOW_PROCS} more")
        if plan.others:
            lines += ["", f"[dim]{_plural(len(plan.others), 'process')} of {self.app_name} run as another "
                          "user and are left alone.[/]"]
        text.update("\n".join(lines))
        go.disabled = False
        self.query_one("#cancel", Button).focus()

    @work(thread=True, exclusive=True)
    def _quit(self) -> None:
        plan = self.plan
        assert plan is not None  # noqa: S101
        pids = [p.pid for p in plan.own]
        try:
            desc = proccontrol.request_quit(plan)
        except Exception as exc:
            self.app.call_from_thread(self._finish, f"Could not quit {self.app_name}: {exc}", "error")
            return
        left = proccontrol.wait_gone(plan, GRACE_SECONDS)
        result = "ended" if not left else f"{_plural(len(left), 'process')} still running after {GRACE_SECONDS:.0f} s"
        self._record("quit", pids, f"{desc}; {result}")
        if left:
            self.app.call_from_thread(self._offer_force, left)
        else:
            self.app.call_from_thread(self._finish, f"{self.app_name} quit.", "information")

    def _offer_force(self, left: list[proccontrol.Proc]) -> None:
        self.stage = "force"
        self.query_one("#quit-box").border_title = f"Force Quit {self.app_name}"
        self.query_one("#quit-text", Static).update(
            f"[b]{self.app_name}[/] is still running ({_plural(len(left), 'process')}).\n\n"
            "It may be waiting for you to save changes: check its windows first.\n\n"
            "[b]Force Quit[/] ends it immediately (SIGKILL). [b]Unsaved work will be lost.[/]")
        go = self.query_one("#go", Button)
        go.label, go.variant, go.disabled = "Force Quit", "error", False
        self.query_one("#cancel", Button).disabled = False
        self.query_one("#cancel", Button).focus()

    @work(thread=True, exclusive=True)
    def _force(self) -> None:
        plan = self.plan
        assert plan is not None  # noqa: S101
        targets = proccontrol.alive(plan)
        n = proccontrol.force_quit(plan)
        left = proccontrol.wait_gone(plan, 2.0)
        result = f"SIGKILL to {n}; " + ("ended" if not left else f"{_plural(len(left), 'process')} still running")
        self._record("force quit", [p.pid for p in targets], result)
        if left:
            msg, sev = f"{self.app_name}: {_plural(len(left), 'process')} did not end.", "error"
        else:
            msg, sev = f"{self.app_name} force quit.", "warning"
        self.app.call_from_thread(self._finish, msg, sev)

    def _record(self, action: str, pids: list[int], result: str) -> None:
        try:
            record_process_action(self.app.store.path, self.app_name, action, pids, result)
        except Exception as exc:
            self.app.call_from_thread(self.app.notify, f"Could not record the {action} in the history: {exc}",
                                      severity="warning")

    def _finish(self, message: str, severity: str) -> None:
        self.stage = "done"
        self.app.notify(message, severity=severity)
        self.dismiss(message)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.action_cancel()
        elif event.button.id == "go":
            event.button.disabled = True
            self.query_one("#cancel", Button).disabled = True
            if self.stage == "confirm":
                self.stage = "quitting"
                self.query_one("#quit-text", Static).update(
                    f"Asking [b]{self.app_name}[/] to quit… (waiting up to {GRACE_SECONDS:.0f} s)")
                self._quit()
            elif self.stage == "force":
                self.stage = "quitting"
                self.query_one("#quit-text", Static).update(f"Force quitting [b]{self.app_name}[/]…")
                self._force()

    def action_cancel(self) -> None:
        if self.stage == "quitting":
            return
        self.dismiss(None)
