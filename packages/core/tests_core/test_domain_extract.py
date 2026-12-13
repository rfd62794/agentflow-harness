from pathlib import Path
from types import SimpleNamespace

import pytest

from agentflow_core.domain import gates, identity_rules, queue_block, subtasks
from agentflow_core.domain.queue_state import QueueState, parse, render


def _never():
    raise AssertionError("delegates read on a write nobody vouched as delegated")


def test_a_human_write_never_reads_the_delegate_set():
    queue_block.check_transition("Queued", "Approved", "owner-claude", delegates=_never)
    text = queue_block.apply("# D\n", "Queued", "owner-claude", "2026-10-01 10:00",
                             delegates=_never)
    assert parse(text).status == "Queued"


def test_an_injected_delegate_carries_the_stamp_only_when_vouched():
    name = "claude-extra-overseer"
    assert name not in queue_block.DELEGATE_ACTORS
    extra = lambda: frozenset({name})
    queue_block.check_transition("Queued", "Approved", name,
                                 delegated=True, delegates=extra)
    with pytest.raises(queue_block.TransitionError):
        queue_block.check_transition("Queued", "Approved", name,
                                     delegated=False, delegates=extra)
    with pytest.raises(queue_block.TransitionError):
        queue_block.check_transition("Queued", "Approved", name,
                                     delegated=True, delegates=lambda: queue_block.DELEGATE_ACTORS)
    with pytest.raises(queue_block.TransitionError):
        queue_block.check_transition("Queued", "Approved", "claude-host-c-overseer",
                                     delegated=False, delegates=lambda: queue_block.DELEGATE_ACTORS)


def test_delegates_has_no_default():
    with pytest.raises(TypeError):
        queue_block.check_transition("Queued", "Approved", "owner-claude")


def test_apply_logs_a_carried_stamp_as_delegated():
    start = render(QueueState(status="Queued"))
    out = queue_block.apply(start, "Approved", "devin-overseer", "2026-10-01 10:00",
                            delegated=True, delegates=lambda: queue_block.DELEGATE_ACTORS)
    assert "devin-overseer (delegated) · Queued → Approved" in parse(out).log[-1]


def test_priority_row_validates_against_the_core_bands():
    with pytest.raises(queue_block.TransitionError, match="malformed Priority"):
        queue_block.check_fields(QueueState(priority="whenever"))
    for band in queue_block.PRIORITY_BANDS:
        queue_block.check_fields(QueueState(priority=band))


def test_subtasks_parse_and_check_off_round_trip():
    text = "# P\n\n## Sub-tasks\n- [ ] cover errors | tests | devin | parser failures\n"
    (item,) = subtasks.parse(text).items
    assert (item.title, item.kind, item.assignee) == ("cover errors", "tests", "devin")
    ticked = subtasks.check_off(text, item, "P_cover_errors.md")
    assert "- [x] cover errors → P_cover_errors.md" in ticked
    assert subtasks.parse(ticked).items[0].spawned == "P_cover_errors.md"
    assert subtasks.declared_item(text, title="Cover  Errors", slug="") == item


def _seams(states):
    return SimpleNamespace(
        read_state=lambda path: states.get(Path(path).name),
        default_branch=lambda root: "main",
        merged=lambda root, branch, into, base: branch == "merged-branch",
    )


def test_unmet_reads_only_through_the_given_seams(tmp_path):
    states = {
        "Done.md": QueueState(status="Done"),
        "Rev.md": QueueState(status="Review", branch="merged-branch"),
        "Open.md": QueueState(status="Review", branch="wip"),
    }
    me = QueueState(depends_on=["Done.md", "Rev.md", "Open.md", "Gone.md"])
    assert gates.unmet("R", me, tmp_path, _seams(states)) == [
        "Open.md is in Review, not yet merged", "Gone.md: not found"]


@pytest.mark.parametrize("status", [
    "Done", "Complete", "Completed", "complete", "COMPLETE",
    "Complete (merged, commit abc)", "Completed - merged to main",
    "Done (merged #1)", "Done.", "Resolved", "done; merged",
])
def test_unmet_counts_done_words_as_satisfied(tmp_path, status):
    states = {"Dep.md": QueueState(status=status)}
    assert gates.unmet("R", QueueState(depends_on=["Dep.md"]), tmp_path, _seams(states)) == []


@pytest.mark.parametrize("status", [
    "Review", "Blocked", "Draft", "Queued", "Approved", "In progress", "Superseded",
    "In progress (nearly complete)", "Verified", "Implemented", "Reviewed",
    "Done-ish", "Donezo", "Completion pending", "Completely stuck",
])
def test_unmet_keeps_every_non_done_status_unmet(tmp_path, status):
    states = {"Dep.md": QueueState(status=status)}
    out = gates.unmet("R", QueueState(depends_on=["Dep.md"]), tmp_path, _seams(states))
    assert out and out[0].startswith("Dep.md")


def test_illegal_status_lists_only_non_members(tmp_path):
    states = {"A.md": QueueState(status="Complete"), "B.md": QueueState(status="Done"),
              "C.md": QueueState(status="Complete (merged abc)")}
    me = QueueState(depends_on=["A.md", "B.md", "C.md", "Gone.md"])
    out = gates.illegal_status("R", me, tmp_path, _seams(states))
    assert [line.split(":")[0] for line in out] == ["A.md", "C.md"]
    assert "not a legal status" in out[0]


def test_unmet_names_a_cycle(tmp_path):
    states = {"B.md": QueueState(status="Queued", depends_on=["A.md"])}
    me = QueueState(depends_on=["B.md"])
    out = gates.unmet("R", me, tmp_path, _seams(states), file="A.md")
    assert out[-1] == "dep cycle: A.md -> B.md -> A.md"
    assert gates.held(out, ["B.md"]) == ["B.md", "dep cycle: A.md -> B.md -> A.md"]


def test_core_unmet_has_no_default_seams(tmp_path):
    with pytest.raises(TypeError):
        gates.unmet("R", QueueState(), tmp_path)


MSG = {"at": "t", "from": "devin-host-b", "to": "agent:x", "text": "hi",
       "sig": "s", "sigkey": "host-b"}
KNOWN = {"host-b": [b"k"]}


def test_verdict_uses_the_injected_verify_and_speaks_for():
    yes = lambda *a: True
    no = lambda *a: False
    assert identity_rules.verdict(MSG, KNOWN, yes, yes) is True
    assert identity_rules.verdict(MSG, KNOWN, no, yes) is False
    assert identity_rules.verdict(MSG, KNOWN, yes, no) is False
    assert identity_rules.verdict({**MSG, "sig": ""}, KNOWN, yes, yes) == "unsigned"
    assert identity_rules.verdict(MSG, {}, yes, yes) == "unsigned"


def test_verdict_verifies_the_canonical_bytes():
    seen = []
    identity_rules.verdict(MSG, KNOWN, lambda data, sig, key: seen.append(data) or True,
                           lambda *a: True)
    assert seen == [identity_rules.canonical(MSG)] == [b"t\ndevin-host-b\nagent:x\nhi"]


def test_speaks_for_skips_the_lookup_for_an_empty_name():
    def declared(install):
        raise AssertionError("declared() consulted for an empty name")
    assert identity_rules.speaks_for("", "devin-host-b", declared) is False
    assert identity_rules.speaks_for("host-b", "", declared) is False
    assert identity_rules.speaks_for("host-b", "devin-host-b",
                                     lambda i: {i, "devin-host-b"}) is True


def test_known_peer_asks_each_known_install():
    asked = []
    assert identity_rules.known_peer(
        "devin-host-b", {"a": [], "b": []},
        lambda install, agent: asked.append(install) or install == "b") is True
    assert asked == ["a", "b"]


def _block(depends):
    return ("<!-- queue:start -->\n| Field | Value |\n|---|---|\n| Status | Queued |\n"
            f"| Depends on | {depends} |\n<!-- queue:end -->\n")


@pytest.mark.parametrize("cell", ["none", "None", "NONE", "n/a", "N/A", "-", "—", ""])
def test_depends_on_empty_equivalents_are_no_dependency(cell):
    assert parse(_block(cell)).depends_on == []


def test_depends_on_multi_and_repo_file_entries_still_parse():
    assert parse(_block("A.md, Other:B.md")).depends_on == ["A.md", "Other:B.md"]
    assert parse(_block("none, A.md")).depends_on == ["A.md"]
    assert parse(_block("Other:C.md")).depends_on == ["Other:C.md"]
