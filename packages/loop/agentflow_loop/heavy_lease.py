"""A lease file that allows one memory-hungry job to start at a time."""

from __future__ import annotations

import json
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

FILE_NAME = "heavy-lease.json"
DEVIN_FILE_NAME = "heavy-lease-devin.json"
GUARD_NAME = "heavy-lease.lock"
GUARD_STALE_S = 10.0
GUARD_WAIT_S = 2.0


def _path(state_dir, kind="verify") -> Path:
    return Path(state_dir) / (DEVIN_FILE_NAME if kind == "devin" else FILE_NAME)


def _read(state_dir, kind="verify") -> dict | None:
    try:
        data = json.loads(_path(state_dir, kind).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def read(state_dir) -> dict | None:
    return _read(state_dir, "verify")


def read_devin(state_dir) -> dict | None:
    return _read(state_dir, "devin")


def _write(state_dir, lease: dict) -> None:
    path = _path(state_dir, str(lease.get("kind") or "verify"))
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".heavy-lease-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(lease, handle)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def live(lease, now, pid_alive, ttl_s) -> bool:
    if not isinstance(lease, dict):
        return False
    try:
        if now - float(lease.get("since", 0)) >= float(ttl_s):
            return False
    except (TypeError, ValueError):
        return False
    settle = lease.get("settle_until")
    try:
        if settle is not None and float(settle) > now:
            return True
    except (TypeError, ValueError):
        pass
    if lease.get("kind") == "devin":
        return False
    try:
        return bool(pid_alive(int(lease.get("pid") or 0)))
    except Exception:
        return False


@contextmanager
def _guard(state_dir):
    path = Path(state_dir) / GUARD_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + GUARD_WAIT_S
    held = False
    while True:
        try:
            os.close(os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            held = True
            break
        except FileExistsError:
            try:
                if time.time() - path.stat().st_mtime > GUARD_STALE_S:
                    path.unlink()
            except OSError:
                pass
        except OSError:
            break
        if time.monotonic() >= deadline:
            break
        time.sleep(0.02)
    try:
        yield held
    finally:
        if held:
            try:
                path.unlink()
            except OSError:
                pass


def _cold(lease, now, warm_s) -> bool:
    try:
        warm = float(warm_s)
    except (TypeError, ValueError):
        return True
    if warm <= 0:
        return True
    try:
        return float(now) - float(lease.get("since")) < warm
    except (TypeError, ValueError, AttributeError):
        return True


def describe(lease, now, warm_s=None) -> str:
    kind = lease.get("kind") if isinstance(lease, dict) else None
    kind = kind or "heavy"
    try:
        age = float(now) - float(lease.get("since"))
    except (TypeError, ValueError, AttributeError):
        age = None
    if age is None or warm_s is None or age < float(warm_s):
        return f"{kind} start in progress"
    return f"{kind} running {int(age // 60)} min"


def acquire(state_dir, holder, kind, pid, now, pid_alive, ttl_s,
            settle_s=None, warm_s=None) -> bool:
    with _guard(state_dir) as held:
        if not held:
            return False
        verify_rec = read(state_dir)
        devin_rec = read_devin(state_dir)
        if live(verify_rec, now, pid_alive, ttl_s) \
                and verify_rec.get("holder") != holder:
            if kind != "devin" or _cold(verify_rec, now, warm_s):
                return False
        if live(devin_rec, now, pid_alive, ttl_s) \
                and devin_rec.get("holder") != holder:
            return False
        _write(state_dir, {
            "holder": holder, "kind": kind, "pid": int(pid), "since": float(now),
            "settle_until": (float(now) + float(settle_s)) if settle_s else None})
        return True


def release(state_dir, holder) -> None:
    if not holder:
        return
    with _guard(state_dir) as held:
        if not held:
            return
        for kind in ("verify", "devin"):
            current = _read(state_dir, kind)
            if isinstance(current, dict) and current.get("holder") == holder:
                try:
                    _path(state_dir, kind).unlink()
                except OSError:
                    pass
