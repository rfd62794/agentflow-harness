from dataclasses import replace
from datetime import datetime, timedelta

from agentflow_core.domain.order import (
    HELD_STATUSES, HUMAN_STATUSES, STATUSES, SUPERSEDED,
    Order, derive_status, is_unplanned, reopen,
)


def test_no_children_derives_open():
    assert derive_status("open", []) == "open"
    assert derive_status("planned", []) == "open"


def test_all_children_done_derives_shipped():
    assert derive_status("working", ["Done"]) == "shipped"
    assert derive_status("working", ["Done", "Done", "Done"]) == "shipped"


def test_any_blocked_child_derives_deciding():
    assert derive_status("working", ["Done", "Blocked"]) == "deciding"
    assert derive_status("working", ["In progress", "Blocked"]) == "deciding"


def test_a_child_in_progress_or_review_derives_working():
    assert derive_status("planned", ["In progress"]) == "working"
    assert derive_status("planned", ["Queued", "Review"]) == "working"


def test_children_but_none_moving_derives_planned():
    assert derive_status("open", ["Queued", "Approved"]) == "planned"
    assert derive_status("open", ["Draft"]) == "planned"


def test_accepted_and_returned_are_never_derived():
    for status in ("accepted", "returned"):
        assert derive_status(status, []) == status
        assert derive_status(status, ["Done", "Done"]) == status
        assert derive_status(status, ["Blocked"]) == status
        assert derive_status(status, ["In progress"]) == status


def test_superseded_is_held_like_a_human_status():
    assert SUPERSEDED == "superseded"
    assert "superseded" in STATUSES
    assert "superseded" not in HUMAN_STATUSES
    assert "superseded" in HELD_STATUSES
    for children in ([], ["Done", "Done"], ["Blocked"], ["In progress"]):
        assert derive_status("superseded", children) == "superseded"


def test_reopen_returns_an_open_order_with_the_note_logged():
    order = Order(slug="fans", promise="faster search", status="returned",
                  decisions=({"question": "q", "default": "d", "asked_at": "t"},))
    reopened = reopen(order, "needs a clearer title")
    assert reopened.status == "open"
    assert order.status == "returned"
    assert len(reopened.decisions) == 2
    assert reopened.decisions[-1]["question"] == "needs a clearer title"


def test_is_unplanned_at_the_open_hours_boundary():
    now = datetime(2026, 9, 26, 12, 0, 0)
    order = Order(slug="x", promise="p")
    just_under = replace(order, opened_at=now - timedelta(hours=23, minutes=59))
    just_over = replace(order, opened_at=now - timedelta(hours=24, minutes=1))
    assert not is_unplanned(just_under, now)
    assert is_unplanned(just_over, now)


def test_is_unplanned_needs_no_children_and_a_known_opened_at():
    now = datetime(2026, 9, 26, 12, 0, 0)
    old = Order(slug="x", promise="p", opened_at=now - timedelta(hours=48))
    assert not is_unplanned(replace(old, children=("Child_Directive.md",)), now)
    assert not is_unplanned(Order(slug="x", promise="p"), now)
    assert not is_unplanned(old, now, open_hours=96.0)
    assert is_unplanned(old, now.astimezone())
