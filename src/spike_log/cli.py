"""Command line entry point: `spike-log [tui|start|stop|daemon|install-agent|uninstall-agent|status|config]`."""
from __future__ import annotations

import argparse
import sys
import time

from . import config as config_mod
from . import control, migrate, paths


def _run(result: tuple[bool, str]) -> int:
    ok, msg = result
    print(msg, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


def status() -> int:
    from . import __version__

    st = control.status()
    print(f"Version:  {__version__}")
    if st.running:
        ver = st.version or "before 0.2.0"
        stale = "" if ver == __version__ else " (restart it to run this version: `spike-log stop`, `spike-log start`)"
        print(f"Menu bar app: running (pid {st.pid}, version {ver}){stale}")
    else:
        print("Menu bar app: stopped (start it with `spike-log start` or from the dashboard's Menu bar tab)")
    print(f"Start at login: {'on' if st.login_enabled else 'off'}")
    print(f"Config:   {paths.config_file()}")
    print(f"History:  {paths.db_file()}")
    print(f"Logs:     {paths.log_dir()}")
    if paths.db_file().exists():
        from .store import Store

        db = Store(readonly=True)
        latest = db.latest_sample_ts()
        n = db.db.execute("SELECT COUNT(*) FROM samples").fetchone()[0]
        db.close()
        if latest:
            print(f"Records:  {n}, last {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(latest))}")
    return 0


def cleanup() -> int:
    from .store import Store

    cfg = config_mod.load()
    st = Store()
    res = st.cleanup(cfg.sampling.retention_days)
    st.close()
    print(f"Removed history older than {cfg.sampling.retention_days} days. "
          f"Database: {res['before'] / 2**20:.1f} MB -> {res['after'] / 2**20:.1f} MB"
          + ("" if res["vacuumed"] else " (not compacted: it is in use; try again with the dashboard closed)"))
    return 0


def main(argv: list[str] | None = None) -> int:
    from . import __version__

    ap = argparse.ArgumentParser(prog="spike-log", description="macOS system monitor")
    ap.add_argument("--version", action="version", version=f"spike-log {__version__}")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("tui", help="open the dashboard (default)")
    sub.add_parser("start", help="start the menu bar app if it is not running")
    sub.add_parser("stop", help="stop the menu bar app")
    d = sub.add_parser("daemon", help="run the collector and menu bar app in the foreground")
    d.add_argument("--headless", action="store_true", help="no menu bar, just collect and alert")
    d.add_argument("--log-file", action="store_true", help="log to ~/Library/Logs/spike-log instead of stderr")
    sub.add_parser("install-agent", help="start the menu bar app at login (and start it now)")
    sub.add_parser("uninstall-agent", help="don't start the menu bar app at login")
    sub.add_parser("status", help="show whether the menu bar app runs, and file locations")
    sub.add_parser("config", help="print the config file path (creates it with defaults)")
    sub.add_parser("cleanup", help="delete expired history and compact the database now (also runs daily)")
    args = ap.parse_args(argv)

    if args.cmd != "daemon":
        for line in migrate.run():
            print(line)

    if args.cmd in (None, "tui"):
        from .tui.app import run

        return run()
    if args.cmd == "start":
        return _run(control.start())
    if args.cmd == "stop":
        return _run(control.stop())
    if args.cmd == "daemon":
        from . import daemon

        return daemon.run_headless() if args.headless else daemon.run_menubar(to_file=args.log_file)
    if args.cmd == "install-agent":
        return _run(control.enable_login())
    if args.cmd == "uninstall-agent":
        return _run(control.disable_login())
    if args.cmd == "status":
        return status()
    if args.cmd == "cleanup":
        return cleanup()
    if args.cmd == "config":
        print(config_mod.ensure_exists())
        return 0
    return 2
