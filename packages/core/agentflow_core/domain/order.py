"""An order: one outcome the owner wants, with its status derived from its directives."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

DONE = "Done"
BLOCKED = "Blocked"
IN_PROGRESS = "In progress"
REVIEW = "Review"

HUMAN_STATUSES = ("accepted", "returned")

SUPERSEDED = "superseded"

HELD_STATUSES = HUMAN_STATUSES + (SUPERSEDED,)

STATUSES = ("open", "planned", "working", "deciding", "shipped") + HELD_STATUSES


@dataclass(frozen=True)
class Order:
    slug: str
    promise: str
    acceptance: str | None = None
    delivery: str | None = None
    status: str = "open"
    level: str | None = None
    children: tuple[str, ...] = ()
    decisions: tuple[dict, ...] = ()
    opened_at: datetime | None = None


def derive_status(current: str, child_statuses: Sequence[str]) -> str:
    if current in HELD_STATUSES:
        return current
    statuses = list(child_statuses)
    if not statuses:
        return "open"
    if all(s == DONE for s in statuses):
        return "shipped"
    if any(s == BLOCKED for s in statuses):
        return "deciding"
    if any(s in (IN_PROGRESS, REVIEW) for s in statuses):
        return "working"
    return "planned"


def reopen(order: Order, note: str) -> Order:
    entry = {"question": note, "default": None, "asked_at": None}
    return replace(order, status="open", decisions=order.decisions + (entry,))


def is_unplanned(order: Order, now: datetime, open_hours: float = 24.0) -> bool:
    if order.children:
        return False
    opened = order.opened_at
    if not isinstance(opened, datetime):
        return False
    if (opened.tzinfo is None) != (now.tzinfo is None):
        opened = opened.replace(tzinfo=None)
        now = now.replace(tzinfo=None)
    return now - opened > timedelta(hours=open_hours)
