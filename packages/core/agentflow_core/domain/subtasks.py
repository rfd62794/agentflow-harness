"""Parse and tick off a directive's subtask checklist."""

from __future__ import annotations

import re
from typing import NamedTuple

_HEADING_RE = re.compile(r"^##\s+sub-?tasks\s*$", re.IGNORECASE)
_SECTION_END_RE = re.compile(r"^#{1,2}(?:\s|$)")
_ITEM_RE = re.compile(r"^\s*-\s*\[(?P<mark>[ xX])\]\s*(?P<body>.*?)\s*$")
_BULLET_RE = re.compile(r"^\s*[-*+]\s+")
_SPAWNED_RE = re.compile(r"^(?P<title>.+?)\s*→\s*(?P<target>\S+)\s*$")
_AFTER_RE = re.compile(r"after\s+([A-Za-z0-9][A-Za-z0-9_-]*)")


class SubtaskItem(NamedTuple):
    title: str
    kind: str | None
    assignee: str | None
    scope: str | None
    checked: bool
    spawned: str | None
    line_no: int
    raw: str
    after: str | None = None


class Subtasks(NamedTuple):
    items: list[SubtaskItem]
    malformed: list[str]


def parse(text: str, *, heading_re: re.Pattern = _HEADING_RE) -> Subtasks:
    items: list[SubtaskItem] = []
    malformed: list[str] = []
    in_section = False
    for i, line in enumerate(text.splitlines()):
        if not in_section:
            if heading_re.match(line.strip()):
                in_section = True
            continue
        if _SECTION_END_RE.match(line):
            break
        item = _ITEM_RE.match(line)
        if item is None:
            if _BULLET_RE.match(line):
                malformed.append(line.strip())
            continue
        body = item.group("body")
        if item.group("mark").lower() == "x":
            spawned = _SPAWNED_RE.match(body)
            items.append(SubtaskItem(
                title=spawned.group("title") if spawned else body,
                kind=None, assignee=None, scope=None, checked=True,
                spawned=spawned.group("target") if spawned else None,
                line_no=i, raw=line))
            continue
        fields = [field.strip() for field in body.split("|")]
        after = None
        if len(fields) == 5:
            match = _AFTER_RE.fullmatch(fields[4])
            if match is None:
                malformed.append(line.strip())
                continue
            after = match.group(1)
            fields = fields[:4]
        if len(fields) != 4 or not fields[0] or not fields[3]:
            malformed.append(line.strip())
            continue
        title, kind, assignee, scope = fields
        items.append(SubtaskItem(
            title=title,
            kind=None if kind in ("", "-") else kind,
            assignee=None if assignee in ("", "-") else assignee,
            scope=scope, checked=False, spawned=None,
            line_no=i, raw=line, after=after))
    return Subtasks(items, malformed)


def _ending(line: str) -> str:
    return "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""


def check_off(text: str, item: SubtaskItem, child: str) -> str | None:
    lines = text.splitlines(keepends=True)
    if 0 <= item.line_no < len(lines) and lines[item.line_no].rstrip("\r\n") == item.raw:
        lines[item.line_no] = f"- [x] {item.title} → {child}{_ending(lines[item.line_no])}"
        return "".join(lines)
    for i, line in enumerate(lines):
        if line.rstrip("\r\n") == item.raw:
            lines[i] = f"- [x] {item.title} → {child}{_ending(line)}"
            return "".join(lines)
    return None


def _slugify(title: str, limit: int = 40) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")
    if len(slug) > limit:
        slug = slug[:limit].rstrip("_")
    return slug or "subtask"


def declared_item(text: str, *, title: str, slug: str) -> SubtaskItem | None:
    norm = " ".join(str(title or "").split()).lower()
    for item in parse(text).items:
        if item.checked:
            continue
        if " ".join(item.title.split()).lower() == norm:
            return item
        if slug and _slugify(item.title) == slug.lower():
            return item
    return None


def _child_body(item: SubtaskItem, parent: str) -> str:
    kind = f" ({item.kind})" if item.kind else ""
    scope = item.scope or item.title
    return f"""## 1. Why this exists

Child of `{parent}`{kind}: the `{item.title}` line of its `## Sub-tasks`
checklist. The parent's scope owns this work; this directive is the bounded
piece of it.

## 2. Scope

{scope}

## 3. Rules

- child of {parent}: your scope is the subset named above; never widen it.

## 4. Completion criteria

- [ ] The scope in §2 is done and verified by the repo's own tests.
- [ ] Nothing outside the scope named above changed.
"""
