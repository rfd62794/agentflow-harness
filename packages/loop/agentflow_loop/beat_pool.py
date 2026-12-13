"""Run the steps of a loop pass concurrently within their budgets."""

from __future__ import annotations

import threading
import time

from agentflow_loop import beat_budget


class Skipped(Exception):
    pass


def pooled(rows: list[dict], fn, phase: str, *, end: float, workers: int,
           budget_s: float) -> dict:
    if not rows:
        return {}
    total = len(rows)
    if time.monotonic() >= end:
        raise TimeoutError(f"{phase}: 0 of {total} repos finished "
                           f"(net budget already spent)")
    stop = threading.Event()
    woke = threading.Event()
    box: dict = {}
    done = {"n": 0}

    def guarded(row):
        if stop.is_set() or time.monotonic() >= end:
            raise Skipped()
        try:
            value = fn(row)
        except BaseException as exc:
            box.setdefault("error", exc)
            stop.set()
            woke.set()
            raise
        done["n"] += 1
        return value

    def collect():
        try:
            box["map"] = beat_budget.fan_out(rows, guarded,
                                             workers=workers)
        except BaseException as exc:
            box.setdefault("error", exc)
        finally:
            woke.set()

    threading.Thread(target=collect, daemon=True,
                     name=f"beat-digest-{phase}").start()
    if not woke.wait(timeout=max(0.0, end - time.monotonic())):
        stop.set()
        raise TimeoutError(
            f"{phase}: {done['n']} of {total} repos finished "
            f"before the net budget ({budget_s}s)")
    if "error" in box:
        err = box["error"]
        if isinstance(err, Skipped):
            raise TimeoutError(
                f"{phase}: {done['n']} of {total} repos finished "
                f"before the net budget ({budget_s}s)") from None
        raise err
    return {row["name"]: box["map"][i] for i, row in enumerate(rows)}
