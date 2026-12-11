from dataclasses import replace

from spike_log.collector import AppUsage, DiskUsage, Snapshot

GB = 1024**3


def snap(ts, cpu=10.0, mem=50.0, pressure=1, apps=None, disk_free_pct=50.0, by_owner=None):
    """by_owner: (app, owner) usage for the Live tab; by default each app run by "me"."""
    apps = apps or [AppUsage("Safari", 5.0, 1 * GB, 3), AppUsage("Xcode", 3.0, 2 * GB, 1)]
    total = 500 * GB
    free = int(total * disk_free_pct / 100)
    return Snapshot(
        ts=ts, cpu=cpu, mem_percent=mem, mem_total=16 * GB, mem_used=int(16 * GB * mem / 100), swap_used=0,
        pressure=pressure,
        disks=[DiskUsage("/", "Macintosh HD", total, free, 100 - disk_free_pct)],
        apps=apps,
        by_owner=by_owner if by_owner is not None else [replace(a, owner="me") for a in apps],
    )
