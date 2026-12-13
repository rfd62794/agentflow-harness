"""The typed envelope a dispatched task carries; readers tolerate newer versions."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

CONTRACT_VERSION = 1

WORK_TYPES = frozenset({
    "build", "builder", "checker", "classify", "debug", "design", "dispatch",
    "draft", "fix", "inventory", "mechanical", "merge", "merge-gate",
    "overseer", "plan", "queue_snapshot", "research", "review", "reviewer",
    "spec", "summarize", "summarizer", "triage", "verifier", "verify",
})

BRIEF_KINDS = ("directive", "verify_request", "mail")

_VR_RE = re.compile(r"^vr-[0-9a-z]{1,64}$", re.IGNORECASE)
_DIRECTIVE_RE = re.compile(r"^(?!.*://)\S+\.md$")
_MAIL_PREFIX_RE = re.compile(r"^mail:\S+$", re.IGNORECASE)
_MAIL_ROW_RE = re.compile(r"^\d+$")
_ULID_MID_RE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}-[0-9A-Za-z_-]+$")


def brief_kind(ref: str) -> str | None:
    if not isinstance(ref, str):
        return None
    if _VR_RE.match(ref):
        return "verify_request"
    if _DIRECTIVE_RE.match(ref):
        return "directive"
    if _MAIL_PREFIX_RE.match(ref) or _MAIL_ROW_RE.match(ref) or _ULID_MID_RE.match(ref):
        return "mail"
    return None


class WorkOrderError(ValueError):

    def __init__(self, field_: str, reason: str, detail: str = ""):
        self.field = field_
        self.reason = reason
        where = field_ or "work_order"
        super().__init__(f"{where}: {reason}" + (f" - {detail}" if detail else ""))


@dataclass(frozen=True)
class BudgetWindow:

    budget_class: str
    max_minutes: int | float
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        out = {k: v for k, v in self.extra.items() if k not in ("class", "max_minutes")}
        out["class"] = self.budget_class
        out["max_minutes"] = self.max_minutes
        return out


@dataclass(frozen=True)
class WorkOrder:

    work_type: str
    brief_ref: str
    repo: str
    branch: str
    acceptance: tuple[str, ...]
    budget_window: BudgetWindow
    assigned_employee: str
    contract_version: int = CONTRACT_VERSION
    output_schema_ref: str = ""
    prompt_ref: str | None = None
    extra: dict = field(default_factory=dict)


_FIELDS = frozenset({
    "contract_version", "work_type", "brief_ref", "repo", "branch",
    "acceptance", "budget_window", "assigned_employee", "output_schema_ref",
    "prompt_ref",
})
_BUDGET_FIELDS = frozenset({"class", "max_minutes"})


def _str_field(raw: Mapping, name: str) -> str:
    if name not in raw:
        raise WorkOrderError(name, "missing-field")
    value = raw[name]
    if not isinstance(value, str):
        raise WorkOrderError(name, "bad-type", f"want str, got {type(value).__name__}")
    if not value.strip():
        raise WorkOrderError(name, "empty-value")
    return value


def _budget_window(raw: Mapping) -> BudgetWindow:
    if "budget_window" not in raw:
        raise WorkOrderError("budget_window", "missing-field")
    value = raw["budget_window"]
    if not isinstance(value, Mapping):
        raise WorkOrderError("budget_window", "bad-type",
                             f"want mapping, got {type(value).__name__}")
    cls = value.get("class")
    if cls is None:
        raise WorkOrderError("budget_window.class", "missing-field")
    if not isinstance(cls, str):
        raise WorkOrderError("budget_window.class", "bad-type",
                             f"want str, got {type(cls).__name__}")
    if not cls.strip():
        raise WorkOrderError("budget_window.class", "empty-value")
    minutes = value.get("max_minutes")
    if minutes is None:
        raise WorkOrderError("budget_window.max_minutes", "missing-field")
    if isinstance(minutes, bool) or not isinstance(minutes, (int, float)):
        raise WorkOrderError("budget_window.max_minutes", "bad-type",
                             f"want number, got {type(minutes).__name__}")
    if minutes <= 0:
        raise WorkOrderError("budget_window.max_minutes", "bad-value",
                             f"want > 0, got {minutes!r}")
    extra = {k: v for k, v in value.items() if k not in _BUDGET_FIELDS}
    return BudgetWindow(budget_class=cls, max_minutes=minutes, extra=extra)


def validate(raw: Mapping) -> WorkOrder:
    if not isinstance(raw, Mapping):
        raise WorkOrderError("", "not-a-mapping", f"got {type(raw).__name__}")

    version = raw.get("contract_version")
    if version is None:
        raise WorkOrderError("contract_version", "missing-field")
    if isinstance(version, bool) or not isinstance(version, int):
        raise WorkOrderError("contract_version", "bad-type",
                             f"want int, got {type(version).__name__}")
    if version < 1:
        raise WorkOrderError("contract_version", "bad-value", f"want >= 1, got {version}")

    work_type = _str_field(raw, "work_type")
    brief_ref = _str_field(raw, "brief_ref")
    if brief_kind(brief_ref) is None:
        raise WorkOrderError("brief_ref", "unknown-brief",
                             f"{brief_ref!r} is no directive path, vr- id or mail id")
    repo = _str_field(raw, "repo")
    branch = _str_field(raw, "branch")

    if "acceptance" not in raw:
        raise WorkOrderError("acceptance", "missing-field")
    acceptance = raw["acceptance"]
    if not isinstance(acceptance, (list, tuple)):
        raise WorkOrderError("acceptance", "bad-type",
                             f"want list, got {type(acceptance).__name__}")
    for i, item in enumerate(acceptance):
        if not isinstance(item, str):
            raise WorkOrderError(f"acceptance[{i}]", "bad-type",
                                 f"want str, got {type(item).__name__}")
        if not item.strip():
            raise WorkOrderError(f"acceptance[{i}]", "empty-value")

    budget_window = _budget_window(raw)
    assigned_employee = _str_field(raw, "assigned_employee")
    output_schema_ref = _str_field(raw, "output_schema_ref")

    prompt_ref = raw.get("prompt_ref")
    if prompt_ref is not None:
        if not isinstance(prompt_ref, str):
            raise WorkOrderError("prompt_ref", "bad-type",
                                 f"want str, got {type(prompt_ref).__name__}")
        if not prompt_ref.strip():
            raise WorkOrderError("prompt_ref", "empty-value")

    extra = {k: v for k, v in raw.items() if k not in _FIELDS}
    return WorkOrder(
        work_type=work_type,
        brief_ref=brief_ref,
        repo=repo,
        branch=branch,
        acceptance=tuple(acceptance),
        budget_window=budget_window,
        assigned_employee=assigned_employee,
        contract_version=version,
        output_schema_ref=output_schema_ref,
        prompt_ref=prompt_ref,
        extra=extra,
    )


def to_dict(order: WorkOrder) -> dict:
    out = {
        "contract_version": order.contract_version,
        "work_type": order.work_type,
        "brief_ref": order.brief_ref,
        "repo": order.repo,
        "branch": order.branch,
        "acceptance": list(order.acceptance),
        "budget_window": order.budget_window.to_dict(),
        "assigned_employee": order.assigned_employee,
        "output_schema_ref": order.output_schema_ref,
    }
    if order.prompt_ref is not None:
        out["prompt_ref"] = order.prompt_ref
    for key, value in order.extra.items():
        if key not in _FIELDS:
            out[key] = value
    return out


def loads(text: str) -> WorkOrder:
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise WorkOrderError("", "bad-json", str(exc)) from exc
    return validate(raw)


def dumps(order: WorkOrder) -> str:
    return json.dumps(to_dict(order))
