"""Overseer agents of every kind hold equal rights; this names them."""

from __future__ import annotations

from collections.abc import Iterable

OVERSEER_KINDS = ("claude", "devin", "agy")


def overseer_actors(suffixes: Iterable[str]) -> frozenset[str]:
    names = {f"{kind}-overseer" for kind in OVERSEER_KINDS}
    for suffix in suffixes:
        names |= {f"{kind}-{suffix}-overseer" for kind in OVERSEER_KINDS}
    return frozenset(names)


def overseer_kind(actor: str, actors: frozenset[str]) -> str | None:
    name = str(actor or "").removesuffix(" (delegated)").strip()
    return name.split("-", 1)[0] if name in actors else None


def claim_names(suffixes: Iterable[str]) -> frozenset[str]:
    names: set[str] = set()
    for suffix in suffixes:
        names |= {f"{kind}-{suffix}-overseer" for kind in OVERSEER_KINDS}
        names |= {f"{kind}-{suffix}" for kind in OVERSEER_KINDS if kind != "claude"}
    return frozenset(names)
