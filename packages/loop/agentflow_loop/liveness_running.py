"""Judge whether work recorded as running still is."""

from __future__ import annotations

from datetime import datetime

PROC_STARTED_GRACE_S = 120


def _iso_epoch(text, fallback: float) -> float:
    try:
        return datetime.fromisoformat(str(text)).timestamp()
    except (TypeError, ValueError):
        return fallback


def running_record_alive(record, *, now, minutes, pid_check, proc_started_of,
                         log_fresh) -> tuple[bool, str]:
    pid = getattr(record, "pid", None)
    try:
        if pid and pid_check(pid):
            started = proc_started_of(pid)
            last_write = _iso_epoch(
                getattr(record, "last_activity", None),
                _iso_epoch(getattr(record, "started", None),
                           now.timestamp() if isinstance(now, datetime)
                           else float(now)))
            if started is not None and started <= last_write + PROC_STARTED_GRACE_S:
                return True, f"supervisor-owned {record.session_id} is running"
    except Exception:
        pass
    try:
        if log_fresh():
            return True, (f"supervisor-owned {record.session_id} is running; "
                          f"a log moved inside {minutes}m")
    except Exception:
        pass
    return False, (f"supervisor record stale: state running but pid {pid} is "
                   "gone and the logs are silent")
