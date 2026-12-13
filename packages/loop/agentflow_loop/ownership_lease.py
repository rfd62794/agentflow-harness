"""Ownership expires: no work item stays owned without proof of life."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

OK = "ok"
STALE_IN_PROGRESS = "stale-in-progress"
OWNER_OFFLINE = "owner-offline"

OWNED_STATUSES = ("Queued", "Approved", "In progress", "Blocked")

DEFAULT_STALE_HOURS = 6.0
DEFAULT_OFFLINE_DAYS = 3.0
DEFAULT_OFFLINE_ACTORS = frozenset({"claude-cloud"})


@dataclass(frozen=True)
class OwnershipSettings:
    stale_in_progress_hours: float = DEFAULT_STALE_HOURS
    owner_offline_days: float = DEFAULT_OFFLINE_DAYS
    offline_actors: frozenset = DEFAULT_OFFLINE_ACTORS
    reassign_to: str | None = None


@dataclass(frozen=True)
class Verdict:
    kind: str = OK
    reason: str = ""


def _number(value, default: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return default
    return float(value)


def from_queue_config(queue: dict) -> OwnershipSettings:
    queue = queue if isinstance(queue, dict) else {}
    raw_actors = queue.get("ownership_offline_actors")
    if isinstance(raw_actors, (list, tuple)):
        actors = frozenset(str(a) for a in raw_actors if a)
    else:
        actors = DEFAULT_OFFLINE_ACTORS
    reassign = queue.get("ownership_reassign_to")
    return OwnershipSettings(
        stale_in_progress_hours=_number(
            queue.get("ownership_stale_in_progress_hours"), DEFAULT_STALE_HOURS),
        owner_offline_days=_number(
            queue.get("ownership_owner_offline_days"), DEFAULT_OFFLINE_DAYS),
        offline_actors=actors,
        reassign_to=str(reassign) if reassign else None)


def judge(row: dict, now: datetime, settings: OwnershipSettings) -> Verdict:
    status = str(row.get("status") or "")
    if status == "In progress" and not row.get("run_alive"):
        proofs = [t for t in (row.get("last_run_at"), row.get("last_log_at"))
                  if isinstance(t, datetime)]
        newest = max(proofs) if proofs else None
        if newest is None or (now - newest) > timedelta(
                hours=settings.stale_in_progress_hours):
            if newest is None:
                reason = "no live run and no proof of life on record"
            else:
                hours = (now - newest).total_seconds() / 3600.0
                reason = f"no live run; {hours:.1f}h since proof of life"
            return Verdict(STALE_IN_PROGRESS, reason)
    if status in OWNED_STATUSES:
        actor = str(row.get("assigned_to") or "")
        if actor:
            if actor in settings.offline_actors:
                return Verdict(OWNER_OFFLINE,
                               f"{actor} is gone for good (offline_actors)")
            last_seen = row.get("last_seen")
            if isinstance(last_seen, datetime) and (now - last_seen) > timedelta(
                    days=settings.owner_offline_days):
                days = (now - last_seen).total_seconds() / 86400.0
                return Verdict(OWNER_OFFLINE, f"{actor} last seen {days:.1f}d ago")
    return Verdict(OK)


def plan_reassign(row: dict, settings: OwnershipSettings, *,
                  default_assignee: str | None = None) -> str | None:
    dead = str(row.get("assigned_to") or "")
    if dead.startswith("claude-cloud"):
        return "owner"
    for cand in (settings.reassign_to, default_assignee, "owner"):
        if cand and cand != dead:
            return cand
    return None
