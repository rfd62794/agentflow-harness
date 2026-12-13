"""Find the machine-managed block in a markdown file without matching prose that mentions it."""

from __future__ import annotations

import re


def block_pattern(start: str, end: str) -> re.Pattern[str]:
    return re.compile(
        r"^[ \t]*" + re.escape(start) + r"[ \t\r]*$" + r"(.*?)" + r"^[ \t]*" + re.escape(end) + r"[ \t\r]*$",
        re.DOTALL | re.MULTILINE,
    )


def is_marker_line(line: str, marker: str) -> bool:
    return line.strip() == marker


MAX_BLOCK_LINES = 200


def guard_span(match: re.Match[str], *, error_cls: type[Exception], source: str | None = None) -> None:
    where = f" in {source}" if source else ""
    lines = match.group(0).splitlines()
    if len(lines) > MAX_BLOCK_LINES:
        raise error_cls(
            f"located block{where} spans {len(lines)} lines (> {MAX_BLOCK_LINES}); refusing "
            "to write — this usually means the marker text also appears in prose above "
            "the real block"
        )
    headings = [ln for ln in lines if ln.lstrip().startswith("#")]
    if len(headings) > 1:
        raise error_cls(
            f"located block{where} contains {len(headings)} heading lines; refusing to "
            "write — a well-formed block has exactly one"
        )
