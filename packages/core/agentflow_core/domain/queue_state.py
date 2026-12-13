"""The data in a status block, with its parser and renderer."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from agentflow_core.domain.block_anchor import block_pattern

START = "<!-- queue:start -->"
END = "<!-- queue:end -->"

_BLOCK_RE = block_pattern(START, END)
_ROW_RE = re.compile(
    r"^\|\s*(Status|Assigned to|Parent|Depth|Branch|Base branch|Base commit|Head commit|Head remote|Depends on|Policy|Phase|Model|Escalated|Kind|Agent type|Persona|Pipeline|Priority|Execute-On|Change class)\s*\|\s*(.*?)\s*\|\s*$",
    re.MULTILINE,
)


class TransitionError(ValueError):
    pass


STATUSES = ("Draft", "Queued", "Approved", "In progress", "Review", "Done", "Blocked", "Superseded")

EXECUTE_ON = ("local", "cloud-devin", "cloud-claude")


@dataclass(frozen=True)
class QueueState:
    status: str | None = None
    assigned_to: str | None = None
    branch: str | None = None
    base_branch: str | None = None
    log: tuple[str, ...] = ()
    policy: str | None = None
    depends_on: list[str] = field(default_factory=list)
    base_commit: str | None = None
    parent: str | None = None
    depth: int = 0
    phase: str | None = None
    model: str | None = None
    escalated: str | None = None
    agent_type: str | None = None
    persona: str | None = None
    pipeline: str | None = None
    head_commit: str | None = None
    kind: str | None = None
    priority: str | None = None
    head_remote: str | None = None
    execute_on: str | None = None
    change_class: str | None = None


MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$")

ESCALATION_ACTOR = "agentflow-tick"

ESCALATION_STAMP_RE = re.compile(
    rf"^\d{{4}}-\d{{2}}-\d{{2}} \d{{2}}:\d{{2}} · {re.escape(ESCALATION_ACTOR)}"
    r" · Escalated (.*?)(?: — .*)?$"
)


def _stamped(value: str | None, log: tuple[str, ...]) -> str | None:
    if value is None:
        return None
    for entry in log:
        match = ESCALATION_STAMP_RE.match(entry)
        if match and match.group(1) == value:
            return value
    return None


_NO_DEPS = frozenset({"", "-", "—", "–", "none", "n/a", "na"})


def _split_depends(cell: str | None) -> list[str]:
    if not cell:
        return []
    deps = (dep.strip() for dep in cell.split(","))
    return [dep for dep in deps if dep.lower() not in _NO_DEPS]


def parse(text: str) -> QueueState | None:
    match = _BLOCK_RE.search(text)
    if not match:
        return None
    body = match.group(1)
    rows = {key.lower(): (None if value in ("", "-") else value) for key, value in _ROW_RE.findall(body)}
    log = tuple(line[2:].strip() for line in body.splitlines() if line.startswith("- "))
    depends = rows.get("depends on")
    raw_depth = rows.get("depth")
    try:
        depth = int(raw_depth) if raw_depth is not None else 0
    except ValueError:
        depth = raw_depth
    return QueueState(
        status=rows.get("status"),
        assigned_to=rows.get("assigned to"),
        branch=rows.get("branch"),
        base_branch=rows.get("base branch"),
        policy=rows.get("policy"),
        depends_on=_split_depends(depends),
        base_commit=rows.get("base commit"),
        parent=rows.get("parent"),
        depth=depth,
        phase=rows.get("phase"),
        model=rows.get("model"),
        escalated=_stamped(rows.get("escalated"), log),
        agent_type=rows.get("agent type"),
        persona=rows.get("persona"),
        pipeline=rows.get("pipeline"),
        head_commit=rows.get("head commit"),
        head_remote=rows.get("head remote"),
        kind=rows.get("kind"),
        priority=rows.get("priority"),
        execute_on=rows.get("execute-on"),
        change_class=rows.get("change class"),
        log=log,
    )


def render(state: QueueState) -> str:
    if state.status is not None and state.status not in STATUSES:
        raise TransitionError(f"unknown status {state.status!r}; use one of {STATUSES}")

    def cell(value: str | None) -> str:
        return value or "-"

    lines = [
        START,
        "## Queue",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| Status | {cell(state.status)} |",
        f"| Assigned to | {cell(state.assigned_to)} |",
        *([f"| Parent | {state.parent} |"] if state.parent else []),
        *([f"| Depth | {state.depth} |"] if state.depth else []),
        f"| Branch | {cell(state.branch)} |",
        f"| Base branch | {cell(state.base_branch)} |",
        *([f"| Depends on | {', '.join(state.depends_on)} |"] if state.depends_on else []),
        *([f"| Base commit | {state.base_commit} |"] if state.base_commit else []),
        *([f"| Head commit | {state.head_commit} |"] if state.head_commit else []),
        *([f"| Head remote | {state.head_remote} |"] if state.head_remote else []),
        *([f"| Policy | {state.policy} |"] if state.policy else []),
        *([f"| Priority | {state.priority} |"] if state.priority else []),
        *([f"| Phase | {state.phase} |"] if state.phase else []),
        *([f"| Model | {state.model} |"] if state.model else []),
        *([f"| Escalated | {state.escalated} |"] if state.escalated else []),
        *([f"| Kind | {state.kind} |"] if state.kind else []),
        *([f"| Agent type | {state.agent_type} |"] if state.agent_type else []),
        *([f"| Persona | {state.persona} |"] if state.persona else []),
        *([f"| Pipeline | {state.pipeline} |"] if state.pipeline else []),
        *([f"| Execute-On | {state.execute_on} |"] if state.execute_on else []),
        *([f"| Change class | {state.change_class} |"] if state.change_class else []),
        "",
        "**Status log**",
        *(f"- {entry}" for entry in state.log),
        END,
    ]
    return "\n".join(lines)
