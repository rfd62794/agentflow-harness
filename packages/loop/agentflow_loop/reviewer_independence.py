"""Keep the reviewer from being the same model as the builder."""

from __future__ import annotations


def _text(value) -> str:
    return str(value or "").strip()


def reviewer_model(dispatch) -> str:
    dispatch = dispatch if isinstance(dispatch, dict) else {}
    if dispatch.get("independent_lane") and _text(dispatch.get("reviewer_model")):
        return _text(dispatch["reviewer_model"])
    return _text(dispatch.get("cheap_model")) or _text(dispatch.get("default_model"))


def check(dispatch) -> list[tuple[bool, str]]:
    dispatch = dispatch if isinstance(dispatch, dict) else {}
    out: list[tuple[bool, str]] = []
    slug = reviewer_model(dispatch)
    default = _text(dispatch.get("default_model"))
    if slug and slug == default:
        out.append((True, f"reviewer independence: reviewer model == builder model ({slug}); "
                          "set [dispatch] independent_lane and reviewer_model"))
    if dispatch.get("independent_lane") and not _text(dispatch.get("reviewer_model")):
        out.append((True, "reviewer independence: [dispatch] independent_lane is true but "
                          "reviewer_model is empty - the reviewer still resolves to "
                          f"{slug or 'the default'}; set reviewer_model"))
    return out
