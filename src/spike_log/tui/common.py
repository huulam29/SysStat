from __future__ import annotations

import time

GB = 1024**3
MB = 1024**2


def fmt_bytes(n: float) -> str:
    if n >= GB:
        return f"{n / GB:.1f} GB"
    return f"{n / MB:.0f} MB"


def fmt_ts(ts: float, with_date: bool = True) -> str:
    return time.strftime("%a %d %b %H:%M:%S" if with_date else "%H:%M:%S", time.localtime(ts))


def fmt_duration(sec: float) -> str:
    sec = int(sec)
    if sec < 60:
        return f"{sec}s"
    if sec < 3600:
        return f"{sec // 60}m {sec % 60:02d}s"
    return f"{sec // 3600}h {(sec % 3600) // 60:02d}m"


def bar(pct: float, width: int = 30) -> str:
    """Text gauge coloured by level."""
    pct = max(0.0, min(100.0, pct))
    filled = round(pct / 100 * width)
    colour = "green" if pct < 60 else "yellow" if pct < 85 else "red"
    return f"[{colour}]{'█' * filled}[/][dim]{'░' * (width - filled)}[/]"


def refill(table, rows: list[tuple[str, tuple]]) -> bool:
    """Replace a DataTable's rows without moving what the user is looking at (D-030)."""
    if getattr(table, "_spike_log_rows", None) == rows:
        return False
    selected = None
    if table.row_count and table.cursor_row >= 0:
        try:
            selected = table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value
        except Exception:
            selected = None
    scroll_y = table.scroll_y
    table.clear()
    for key, cells in rows:
        table.add_row(*cells, key=key)
    table._spike_log_rows = rows
    table.call_after_refresh(table.scroll_to, y=scroll_y, animate=False)
    if selected is not None:
        for i, (key, _) in enumerate(rows):
            if key == selected:
                table.move_cursor(row=i, animate=False, scroll=False)
                break
    return True


def set_column_label(table, key: str, label) -> None:
    """Change a DataTable column's header text (D-031)."""
    table.columns[key].label = label
    clear = getattr(table, "_clear_caches", None)
    if clear is not None:
        clear()
    table.refresh()
