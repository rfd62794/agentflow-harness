"""Keep the steps of one loop pass inside a time budget."""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

ENV_TOTAL_S = "AGENTFLOW_BEAT_DIGEST_BUDGET_S"
ENV_SOURCE_S = "AGENTFLOW_BEAT_DIGEST_SOURCE_TIMEOUT_S"


@dataclass(frozen=True)
class Budget:
    total_s: float = 90.0
    per_source_s: float = 60.0

    @classmethod
    def from_env(cls, env: Mapping) -> "Budget":

        def _num(name: str, default: float) -> float:
            try:
                return float(env.get(name))
            except (TypeError, ValueError):
                return default

        return cls(total_s=_num(ENV_TOTAL_S, cls.total_s),
                   per_source_s=_num(ENV_SOURCE_S, cls.per_source_s))


@dataclass(frozen=True)
class Outcome:
    ok: bool
    value: Any = None
    error: BaseException | None = None
    timed_out: bool = False
    elapsed_s: float = 0.0
    limit_s: float = 0.0


def run_sources(tasks: Mapping[str, Callable[[], Any]], budget: Budget,
                *, clock=time.monotonic, start=threading.Thread
                ) -> dict[str, Outcome]:
    t0 = clock()
    bounds = [b for b in (budget.per_source_s, budget.total_s) if b > 0]
    limit = min(bounds) if bounds else 0.0
    done: queue.Queue = queue.Queue()
    for name, fn in tasks.items():
        def work(fn=fn, name=name) -> None:
            try:
                done.put((name, True, fn()))
            except BaseException as exc:
                done.put((name, False, exc))
        start(target=work, daemon=True, name=f"beat-src-{name}").start()

    out: dict[str, Outcome] = {}
    pending = set(tasks)
    while pending:
        try:
            name, ok, value = done.get(
                timeout=None if not limit else max(0.0, limit - (clock() - t0)))
        except queue.Empty:
            break
        pending.discard(name)
        out[name] = Outcome(ok=ok, value=value if ok else None,
                            error=None if ok else value,
                            elapsed_s=round(clock() - t0, 3), limit_s=limit)
    for name in pending:
        out[name] = Outcome(ok=False, timed_out=True,
                            elapsed_s=round(clock() - t0, 3), limit_s=limit)
    return {name: out[name] for name in tasks}


def fan_out(items, fn: Callable[[Any], Any], *, workers: int = 8) -> list:
    items = list(items)
    total = len(items)
    if not total:
        return []
    todo: queue.Queue = queue.Queue()
    done: queue.Queue = queue.Queue()
    for i, item in enumerate(items):
        todo.put((i, item))

    def work() -> None:
        while True:
            try:
                i, item = todo.get_nowait()
            except queue.Empty:
                return
            try:
                done.put((i, True, fn(item)))
            except BaseException as exc:
                done.put((i, False, exc))

    for n in range(min(workers, total)):
        threading.Thread(target=work, daemon=True,
                         name=f"beat-fan-{n}").start()
    results: list = [None] * total
    first_error: BaseException | None = None
    for _ in range(total):
        i, ok, value = done.get()
        if ok:
            results[i] = value
        elif first_error is None:
            first_error = value
    if first_error is not None:
        raise first_error
    return results
