from sysstat.collector import AppUsage, DiskUsage, Snapshot

GB = 1024**3


def snap(ts, cpu=10.0, mem=50.0, pressure=1, apps=None, disk_free_pct=50.0):
    total = 500 * GB
    free = int(total * disk_free_pct / 100)
    return Snapshot(
        ts=ts, cpu=cpu, mem_percent=mem, mem_total=16 * GB, mem_used=int(16 * GB * mem / 100), swap_used=0,
        pressure=pressure,
        disks=[DiskUsage("/", "Macintosh HD", total, free, 100 - disk_free_pct)],
        apps=apps or [AppUsage("Safari", 5.0, 1 * GB, 3), AppUsage("Xcode", 3.0, 2 * GB, 1)],
    )
