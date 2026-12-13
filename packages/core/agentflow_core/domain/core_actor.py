"""The automated actor that may close work on proof of a merge, and the note it must carry."""

from __future__ import annotations

import re

CORE_ACTOR = "agentflow-core"

CLOSE_EDGES = frozenset({("Review", "Done"), ("Review", "Superseded")})

_MERGE_GATE_RE = re.compile(
    r"(?:^|\bnote: )merge-gate: pr=\S+ head=[0-9a-f]{40} merge=[0-9a-f]{40} evidence=\S")
_SUPERSEDE_COMMIT_RE = re.compile(r"superseded_by: commit:[0-9a-f]{4,40}\b")


def merge_gate_note_ok(note: str | None) -> bool:
    text = " ".join((note or "").split())
    if text.startswith("superseded_by:") and not _SUPERSEDE_COMMIT_RE.match(text):
        return False
    return bool(_MERGE_GATE_RE.search(text))


def core_edge_ok(current: str | None, new: str, note: str | None) -> bool:
    if (current, new) not in CLOSE_EDGES or not merge_gate_note_ok(note):
        return False
    return new == "Done" or " ".join((note or "").split()).startswith("superseded_by: commit:")
