"""An install never works on a repository it excludes, however the repository is spelled."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    reason: str = ""


def normalize(repo: str) -> str:
    return repo.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].strip().casefold()


def decide(repo: str, install: str, excluded: tuple[str, ...] | None) -> Verdict:
    if excluded is None:
        return Verdict(
            False,
            f"install exclusion rule [install].exclude_repos is malformed on {install}; "
            "refusing all repos (fail closed)")
    if not excluded:
        return Verdict(True)
    name = normalize(repo or "")
    if not name:
        return Verdict(
            False,
            f"REFUSED by install exclusion rule [install].exclude_repos: repo {repo} "
            f"cannot be named on install {install} (an unknown repo cannot be "
            "proven allowed)")
    if name in {normalize(entry) for entry in excluded}:
        return Verdict(
            False,
            f"REFUSED by install exclusion rule [install].exclude_repos: repo {repo} "
            f"is excluded on install {install}")
    return Verdict(True)
