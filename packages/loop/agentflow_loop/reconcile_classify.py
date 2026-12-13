"""Decide how to bring a repository and its mirrors back into agreement."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


@dataclass(frozen=True)
class SideCommit:
    sha: str
    subject: str
    paths: tuple[str, ...]
    is_merge: bool = False
    patch_in_other: bool = False


@dataclass(frozen=True)
class RemoteFacts:
    name: str
    ahead: int
    behind: int
    remote_only: tuple[SideCommit, ...]
    local_only: tuple[SideCommit, ...]
    local_only_published_elsewhere: frozenset[str]


@dataclass(frozen=True)
class Facts:
    branch: str
    tracked_dirty: bool
    in_progress: bool
    locked: bool
    canonical: RemoteFacts | None
    mirrors: tuple[RemoteFacts, ...]


class Relation(str, Enum):
    EQUAL = "equal"
    FF = "ff"
    AHEAD_UNPUBLISHED = "ahead_unpublished"
    AHEAD_PUBLISHED = "ahead_published"
    DIVERGED_QUEUE_ONLY = "diverged_queue_only"
    DIVERGED_REAL = "diverged_real"


@dataclass(frozen=True)
class Action:
    kind: str
    remote: str | None
    detail: str


ACTION_KINDS: frozenset[str] = frozenset({
    "ff_local", "rebase_local", "merge_remote", "push_canonical",
    "push_mirror", "report", "none",
})

QUEUE_PATH_PREFIXES: tuple[str, ...] = ("docs/directives/", "docs/coverage/")
QUEUE_PATH_FILES: tuple[str, ...] = ("STATUS.md",)


def is_queue_path(path: str) -> bool:
    return path.startswith(QUEUE_PATH_PREFIXES) or path in QUEUE_PATH_FILES


def _queue_only(commit: SideCommit) -> bool:
    return not commit.is_merge and all(is_queue_path(p) for p in commit.paths)


def _report(remote: str | None, detail: str) -> Action:
    return Action("report", remote, detail)


def classify(remote: RemoteFacts) -> Relation:
    if remote.ahead == 0 and remote.behind == 0:
        return Relation.EQUAL
    if remote.ahead == 0:
        return Relation.FF
    if remote.behind == 0:
        published = {c.sha for c in remote.local_only} & remote.local_only_published_elsewhere
        return Relation.AHEAD_PUBLISHED if published else Relation.AHEAD_UNPUBLISHED
    commits = [c for c in remote.remote_only + remote.local_only if not c.patch_in_other]
    if all(_queue_only(c) for c in commits):
        return Relation.DIVERGED_QUEUE_ONLY
    return Relation.DIVERGED_REAL


def plan(facts: Facts) -> list[Action]:
    if facts.locked:
        return [_report(None, "reconcile lock held")]
    if facts.branch != "main":
        return [_report(None, f"HEAD on {facts.branch}, not main")]
    if facts.in_progress:
        return [_report(None, "merge or rebase in progress")]
    if facts.canonical is None:
        return [_report(None, "canonical unreachable")]

    actions, stop = _canonical_leg(facts.canonical, facts.tracked_dirty)
    if stop:
        return actions
    for mirror in facts.mirrors:
        actions.extend(_mirror_leg(mirror, facts.canonical.name, facts.tracked_dirty))
    return actions


def _canonical_leg(remote: RemoteFacts, tracked_dirty: bool) -> tuple[list[Action], bool]:
    relation = classify(remote)
    if relation is Relation.EQUAL:
        return [Action("none", remote.name, "local main == canonical")], False
    if relation is Relation.FF:
        if tracked_dirty:
            return [_report(remote.name, f"{remote.behind} behind, dirty")], False
        return [Action("ff_local", remote.name,
                       f"fast-forward local main to {remote.name}/main")], False
    if relation is Relation.AHEAD_UNPUBLISHED:
        unpublished = [c for c in remote.local_only if not c.patch_in_other]
        if all(_queue_only(c) for c in unpublished):
            return [
                Action("rebase_local", remote.name,
                       f"rebase {remote.ahead} unpublished queue commit(s) onto {remote.name}/main"),
                Action("push_canonical", remote.name,
                       "push local main to canonical"),
            ], False
        return [_report(remote.name,
                        "unpublished non-queue commits; refusing to rebase")], False
    if relation is Relation.AHEAD_PUBLISHED:
        return [Action("push_canonical", remote.name,
                       "push local main to canonical; executor re-checks ancestry")], False
    if relation is Relation.DIVERGED_QUEUE_ONLY:
        if tracked_dirty:
            return [_report(remote.name, "diverged queue-only, dirty tree")], False
        return [
            Action("merge_remote", remote.name,
                   f"merge {remote.name}/main into local main under the conflict rule"),
            Action("push_canonical", remote.name,
                   "push merged local main to canonical"),
        ], False
    return [_report(remote.name,
                    "diverged real: non-queue commits on a side; no mirror actions")], True


def _mirror_leg(remote: RemoteFacts, canonical_name: str,
                tracked_dirty: bool) -> list[Action]:
    relation = classify(remote)
    if relation is Relation.EQUAL:
        return [Action("none", remote.name, "mirror in sync")]
    if relation in (Relation.AHEAD_UNPUBLISHED, Relation.AHEAD_PUBLISHED):
        return [Action("push_mirror", remote.name,
                       "mirror behind local; push canonical sha to it, never a rebase")]
    if relation is Relation.DIVERGED_REAL:
        return [_report(remote.name, "diverged real: non-queue commits on a side")]
    incoming = [c for c in remote.remote_only if not c.patch_in_other]
    if not all(_queue_only(c) for c in incoming):
        return [_report(remote.name, "mirror holds real commits local lacks")]
    if tracked_dirty:
        return [_report(remote.name, "mirror ahead queue-only; merge blocked by dirty tree")]
    return [
        Action("merge_remote", remote.name,
               f"merge {remote.name}/main into local main under the conflict rule"),
        Action("push_canonical", canonical_name,
               "push merged local main to canonical"),
        Action("push_mirror", remote.name,
               "push merged local main to mirror"),
    ]
