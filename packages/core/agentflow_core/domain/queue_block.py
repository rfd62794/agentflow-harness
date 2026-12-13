"""The status block inside a directive file, and the rules for who may change it."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime, timedelta

from agentflow_core.domain.overseers import claim_names, overseer_actors
from agentflow_core.domain.block_anchor import MAX_BLOCK_LINES, block_pattern, guard_span, is_marker_line
from agentflow_core.domain.core_actor import CORE_ACTOR, core_edge_ok, merge_gate_note_ok
from agentflow_core.domain.queue_state import (
    _BLOCK_RE, END, ESCALATION_ACTOR, EXECUTE_ON, MODEL_RE, START, STATUSES, QueueState,
    TransitionError, parse, render,
)

PRIORITY_BANDS = ("urgent", "high", "normal", "low")

INSTALL_SUFFIXES = {"host-a": "host-a", "host-b": "host-b",
                    "host-c": "host-c", "host-d": "host-d"}
HOST_SCOPED = {
    f"{agent}-{suffix}": install
    for install, suffix in INSTALL_SUFFIXES.items()
    for agent in ("claude", "devin", "aider", "antigravity")
}
ASSIGNEES = tuple(dict.fromkeys((
    "claude", "claude-host-a", "claude-host-b", "claude-cloud", "devin", "devin-host-a",
    "devin-host-b", "aider", "aider-host-a", "aider-host-b", "antigravity",
    "chatbot", "owner",
) + tuple(HOST_SCOPED) + (
    "devin-any", "claude-review-any", "free-any", "antigravity-any",
)))
SELF_CLAIMING = frozenset({"claude-cloud"})
HUMAN_SCOPED_SUFFIXES = frozenset({"host-a", "host-b", "host-c"})
HUMAN_ACTORS = frozenset(
    {"owner-claude", "chatbot-chat", "owner-slack"}
    | {f"owner-claude-{suffix}" for suffix in HUMAN_SCOPED_SUFFIXES}
)
DELEGATE_ACTORS = OVERSEER_ACTORS = overseer_actors(INSTALL_SUFFIXES.values())
INTERACTIVE_CLAIM_DEVIN = claim_names(INSTALL_SUFFIXES.values())
DISPATCH_ACTORS = HUMAN_ACTORS | DELEGATE_ACTORS | {"agentflow-tick"}


_ALLOWED: dict[str | None, set[str]] = {
    None: {"Draft", "Queued", "Done"},
    "Draft": {"Queued", "Superseded", "Review", "Done"},
    "Queued": {"Draft", "Approved", "In progress", "Superseded", "Review", "Done"},
    "Approved": {"In progress", "Blocked", "Superseded"},
    "In progress": {"Review", "Blocked", "Superseded", "Done", "Approved"},
    "Review": {"Done", "Superseded", "Blocked"},
    "Blocked": {"Queued", "Superseded", "Review", "Done"},
    "Done": set(),
    "Superseded": set(),
}
_HUMAN_ONLY = {("Queued", "Approved"), ("Blocked", "Queued"), ("Review", "Done"), (None, "Done"),
               ("In progress", "Done"), ("Blocked", "Done"), ("Queued", "Review"), ("Draft", "Review"),
               ("Queued", "Done"), ("Draft", "Done")}


POLICY_ACTOR = "backlog-policy"
assert CORE_ACTOR not in HUMAN_ACTORS | DELEGATE_ACTORS | DISPATCH_ACTORS | {POLICY_ACTOR}
_POLICY_RE = re.compile(r"^[a-z][a-z0-9-]{2,39}(?::[a-z][a-z0-9-]{1,39})?$")
_SUBTASK_RE = re.compile(r"^subtask(?::[a-z][a-z0-9-]{1,39})?$")


def _policy_approval(current: str | None, new: str, actor: str, policy: str | None) -> bool:
    if (current, new) != ("Queued", "Approved"):
        return False
    if actor == POLICY_ACTOR:
        return bool(policy and _POLICY_RE.match(policy))
    if actor == AUTO_RETRY_ACTOR:
        return bool(policy and _SUBTASK_RE.match(policy))
    return False


AUTO_RETRY_ACTOR = "agentflow-tick"
AUTO_RETRY_MARKER = "auto-retry 1/1:"

INTERACTIVE_CLAIM_PREFIX = "interactive claim:"


def interactive_claimed(log) -> bool:
    for entry in reversed(tuple(log or ())):
        if "→ In progress" in str(entry):
            return INTERACTIVE_CLAIM_PREFIX in str(entry)
    return False


def _auto_retry(current: str | None, new: str, actor: str, note: str | None,
                log: tuple[str, ...]) -> bool:
    if actor != AUTO_RETRY_ACTOR or not (note or "").startswith(AUTO_RETRY_MARKER):
        return False
    if (current, new) == ("Blocked", "Queued"):
        return not any(AUTO_RETRY_MARKER in entry for entry in log)
    if (current, new) == ("Queued", "Approved"):
        return bool(log) and f"{AUTO_RETRY_ACTOR} · Blocked → Queued — {AUTO_RETRY_MARKER}" in log[-1]
    return False


DIRECTION_ANSWERED_PREFIX = "direction-answered: "


def _direction_answered(current: str | None, new: str, actor: str, note: str | None) -> bool:
    return (
        actor == POLICY_ACTOR
        and (current, new) in {("Queued", "Superseded"), ("Approved", "Superseded")}
        and (note or "").startswith(DIRECTION_ANSWERED_PREFIX)
    )


REQUEUE_COOLDOWN_MINUTES = 60
_LOG_TS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}) · ")
_REQUEUE_RE = re.compile(r" · [^·]* · Blocked → Queued(?: |$)")

_REFUSAL_MARKERS = ("refused", "rejected a tool call", "Refused command")


def _delegate_requeue_check(now: str | None, note: str | None, log: tuple[str, ...],
                            assigned_to: str | None, new_assigned_to: str | None) -> None:
    if not (note or "").strip():
        raise TransitionError("a delegate's requeue needs the cause in note")
    if new_assigned_to is not None and new_assigned_to != assigned_to:
        raise TransitionError(
            "a delegate's requeue cannot reassign; change Assignee in a separate write")
    blocked = [entry for entry in log if "→ Blocked" in entry]
    if blocked:
        last = blocked[-1]
        blocked_note = last.split(" — ", 1)[1] if " — " in last else last
        if any(marker in blocked_note for marker in _REFUSAL_MARKERS):
            if " ".join(note.split()) == " ".join(blocked_note.split()) \
                    or "instead" not in note.lower():
                raise TransitionError("a refused command repeats; say what changes")
    prior = [entry for entry in log if _REQUEUE_RE.search(entry)]
    if not prior:
        return
    try:
        now_dt = datetime.strptime(now or "", "%Y-%m-%d %H:%M")
    except ValueError:
        raise TransitionError("cannot verify the requeue window: no current timestamp")
    window = timedelta(minutes=REQUEUE_COOLDOWN_MINUTES)
    for entry in prior:
        stamp = _LOG_TS_RE.match(entry)
        if stamp is None:
            raise TransitionError(
                "cannot verify the requeue window: a prior requeue entry has no timestamp")
        if now_dt - datetime.strptime(stamp.group(1), "%Y-%m-%d %H:%M") < window:
            raise TransitionError(
                f"requeued already at {stamp.group(1)} — once per directive per hour")


def splice(text: str, state: QueueState, *, source: str | None = None) -> str:
    block = render(state)
    match = _BLOCK_RE.search(text)
    if match:
        guard_span(match, source=source, error_cls=TransitionError)
        return text[:match.start()] + block + text[match.end():]
    return text.rstrip("\n") + "\n\n" + block + "\n"


def check_transition(
    current: str | None, new: str, actor: str, *, branch: str | None = None, note: str | None = None,
    policy: str | None = None, delegated: bool = False, log: tuple[str, ...] = (),
    assigned_to: str | None = None, new_assigned_to: str | None = None,
    now: str | None = None, current_branch: str | None = None, cloud_reattach: bool = False,
    delegates: Callable[[], frozenset[str]]) -> None:
    if new not in STATUSES:
        raise TransitionError(f"unknown status {new!r}; use one of {STATUSES}")
    same_status_reassignment = (
        new == current and new_assigned_to is not None and new_assigned_to != assigned_to
    )
    same_status_branch_move = (
        new == current and branch is not None and branch != current_branch
    )
    if new not in _ALLOWED.get(current, set()) and not same_status_reassignment \
            and not same_status_branch_move:
        raise TransitionError(f"cannot move {current or 'no status'} -> {new}")
    if actor == CORE_ACTOR and not core_edge_ok(current, new, note):
        raise TransitionError(f"{current} -> {new} is refused for {actor!r}: it closes Review rows only, with a merge-gate note")
    self_claim = actor in SELF_CLAIMING and actor == assigned_to
    interactive_claim = (
        (actor.startswith("owner-claude-") or actor in INTERACTIVE_CLAIM_DEVIN)
        and branch is not None
        and (note or "").startswith(INTERACTIVE_CLAIM_PREFIX + " ")
    )
    if (current, new) == ("Approved", "In progress") and actor != "dispatcher" \
            and actor not in HUMAN_ACTORS and not self_claim and not interactive_claim:
        raise TransitionError(
            f"Approved -> In progress happens when the queue dispatches the work; actor {actor!r} cannot set it"
        )
    if (current, new) == ("In progress", "Approved") and actor != "dispatcher":
        raise TransitionError(
            f"In progress -> Approved is the dispatch rollback; actor {actor!r} cannot unclaim it"
        )
    if (current, new) == ("Queued", "In progress") and cloud_reattach and not (note or "").strip():
        raise TransitionError("cloud reattach needs a note naming the repair")
    if (current, new) == ("Queued", "In progress") and not interactive_claim and not cloud_reattach:
        raise TransitionError(
            f"Queued -> In progress is an interactive claim by an install Claude; "
            f"actor {actor!r} cannot make it"
        )
    human_only = (current, new) in _HUMAN_ONLY or new == "Superseded"
    if human_only and actor not in HUMAN_ACTORS and not _policy_approval(current, new, actor, policy):
        delegated_stamp = (
            delegated and actor in delegates()
            and (current, new) in {("Queued", "Approved"), ("Review", "Done"), ("Blocked", "Done"),
                                   ("Queued", "Review"), ("Draft", "Review"),
                                   ("Queued", "Done"), ("Draft", "Done"), ("In progress", "Done")}
        )
        if (not delegated_stamp and delegated and actor in delegates()
                and (current, new) == ("Blocked", "Queued")):
            _delegate_requeue_check(now, note, log, assigned_to, new_assigned_to)
            delegated_stamp = True
        install_claude_stamp = (
            actor.startswith("owner-claude-")
            and (current, new) in {("Review", "Done"), ("Blocked", "Done")}
        )
        evidenced_supersede = (
            (actor.startswith("owner-claude-")
             or (delegated and actor in delegates()))
            and (current, new) in {("Blocked", "Superseded"), ("Review", "Superseded")}
            and (note or "").startswith("superseded_by: ")
        )
        core_merge_close = actor == CORE_ACTOR
        if not delegated_stamp and not install_claude_stamp and not evidenced_supersede \
                and not core_merge_close and not _direction_answered(current, new, actor, note) \
                and not _auto_retry(current, new, actor, note, log):
            raise TransitionError(f"{current} -> {new} is the owner's call; actor {actor!r} cannot make it")
        if delegated_stamp and (note or "").startswith(AUTO_RETRY_MARKER):
            raise TransitionError(f"{current} -> {new} is the owner's call; actor {actor!r} cannot make it")
    if new == "Review" and not branch:
        raise TransitionError("Review needs a Branch (the branch holding the work)")
    if new == "Blocked" and not (note and note.strip()):
        raise TransitionError("Blocked needs a reason in note")
    if current is None and new == "Done" and not (note and note.strip()):
        raise TransitionError("legacy close needs a note citing the evidence (commit or ADR)")
    if current == "In progress" and new == "Done" and not (note and note.strip()):
        raise TransitionError("closing work that skipped Review needs a note citing the merge (PR or commit)")


def check_fields(state: QueueState) -> None:
    if type(state.depth) is not int or state.depth < 0:
        raise TransitionError(f"malformed Depth {state.depth!r}; want a non-negative integer")
    if state.parent is not None and ("/" in state.parent or "\\" in state.parent):
        raise TransitionError(
            f"malformed Parent {state.parent!r}; want a filename in the same docs/directives/"
        )
    if state.priority is not None and state.priority not in PRIORITY_BANDS:
        raise TransitionError(
            f"malformed Priority {state.priority!r}; want one of {PRIORITY_BANDS}"
        )
    if state.execute_on is not None and state.execute_on not in EXECUTE_ON:
        raise TransitionError(f"malformed Execute-On {state.execute_on!r}; want one of {EXECUTE_ON}")


def apply(
    text: str,
    new_status: str,
    actor: str,
    now: str,
    *,
    assigned_to: str | None = None,
    branch: str | None = None,
    base_branch: str | None = None,
    note: str | None = None,
    delegated: bool = False, cloud_reattach: bool = False,
    base_commit: str | None = None,
    head_commit: str | None = None,
    head_remote: str | None = None,
    depends_on: list[str] | None = None,
    source: str | None = None,
    delegates: Callable[[], frozenset[str]],
) -> str:
    if assigned_to is not None and assigned_to not in ASSIGNEES:
        raise TransitionError(f"unknown assignee {assigned_to!r}; use one of {ASSIGNEES}")
    note = " ".join(note.split()) if note else note
    if note and ("<!--" in note or "-->" in note):
        raise TransitionError("note must not contain HTML comment markers")
    if branch and ("<!--" in branch or "-->" in branch):
        raise TransitionError("branch must not contain HTML comment markers")
    if base_branch and ("<!--" in base_branch or "-->" in base_branch):
        raise TransitionError("base_branch must not contain HTML comment markers")
    if branch and ("|" in branch or "\n" in branch or "\r" in branch):
        raise TransitionError("branch must not contain table characters (| or a newline)")
    if base_branch and ("|" in base_branch or "\n" in base_branch or "\r" in base_branch):
        raise TransitionError("base_branch must not contain table characters (| or a newline)")
    if base_commit and ("<!--" in base_commit or "-->" in base_commit):
        raise TransitionError("base_commit must not contain HTML comment markers")
    if base_commit and ("|" in base_commit or "\n" in base_commit or "\r" in base_commit):
        raise TransitionError("base_commit must not contain table characters (| or a newline)")
    if head_commit and ("<!--" in head_commit or "-->" in head_commit):
        raise TransitionError("head_commit must not contain HTML comment markers")
    if head_commit and ("|" in head_commit or "\n" in head_commit or "\r" in head_commit):
        raise TransitionError("head_commit must not contain table characters (| or a newline)")
    if head_remote and ("<!--" in head_remote or "-->" in head_remote):
        raise TransitionError("head_remote must not contain HTML comment markers")
    if head_remote and ("|" in head_remote or "\n" in head_remote or "\r" in head_remote):
        raise TransitionError("head_remote must not contain table characters (| or a newline)")
    current = parse(text) or QueueState()
    check_fields(current)
    new_branch = branch or current.branch
    check_transition(current.status, new_status, actor, branch=new_branch, note=note,
                     policy=current.policy, delegated=delegated, log=current.log,
                     assigned_to=current.assigned_to, new_assigned_to=assigned_to,
                     now=now, current_branch=current.branch, cloud_reattach=cloud_reattach,
                     delegates=delegates)
    shown = f"{actor} (delegated)" if delegated and actor in delegates() else actor
    if new_status == current.status and assigned_to and assigned_to != current.assigned_to:
        entry = f"{now} · {shown} · assignee {current.assigned_to or 'none'} -> {assigned_to}"
    else:
        entry = f"{now} · {shown} · {current.status or 'none'} → {new_status}"
    if note:
        entry += f" — {note}"
    block = render(
        QueueState(
            status=new_status,
            assigned_to=assigned_to or current.assigned_to,
            branch=new_branch,
            base_branch=base_branch or current.base_branch,
            policy=current.policy,
            depends_on=list(current.depends_on) if depends_on is None else list(depends_on),
            base_commit=base_commit or current.base_commit,
            parent=current.parent,
            depth=current.depth,
            phase=current.phase,
            model=current.model,
            escalated=current.escalated,
            agent_type=current.agent_type,
            persona=current.persona,
            pipeline=current.pipeline,
            head_commit=head_commit or current.head_commit,
            head_remote=head_remote or current.head_remote,
            kind=current.kind,
            priority=current.priority,
            execute_on=current.execute_on,
            log=current.log + (entry,),
        )
    )
    match = _BLOCK_RE.search(text)
    if match:
        guard_span(match, source=source, error_cls=TransitionError)
        return text[:match.start()] + block + text[match.end():]
    return text.rstrip("\n") + "\n\n" + block + "\n"


_DONE_WORDS = ("done", "complet", "resolved", "retroactive", "supersed", "verified", "implemented")


def legacy_bucket(explicit_status: str) -> str:
    low = explicit_status.lower()
    if any(word in low for word in _DONE_WORDS):
        return "Done (legacy)"
    if "ready for" in low or "queued" in low:
        return "Queued (legacy)"
    return "Unknown (legacy)"
