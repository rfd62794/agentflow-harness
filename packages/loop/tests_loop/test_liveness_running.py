from datetime import datetime
from types import SimpleNamespace

from agentflow_loop import liveness_running

NOW = datetime(2026, 10, 10, 12, 0)


def _record(**over):
    fields = dict(session_id="s1", pid=8880, state="running",
                  started="2026-10-10T08:00:00",
                  last_activity="2026-10-10T09:00:00")
    fields.update(over)
    return SimpleNamespace(**fields)


def _verdict(record, *, pid_check=lambda pid: False,
             proc_started_of=lambda pid: None, log_fresh=lambda: False):
    return liveness_running.running_record_alive(
        record, now=NOW, minutes=20, pid_check=pid_check,
        proc_started_of=proc_started_of, log_fresh=log_fresh)


def test_running_record_with_dead_pid_and_silent_logs_is_not_alive():
    alive, note = _verdict(_record())
    assert alive is False and "supervisor record stale" in note


def test_running_record_with_live_matching_pid_is_alive():
    started = datetime(2026, 10, 10, 8, 0).timestamp()
    alive, _ = _verdict(_record(), pid_check=lambda pid: True,
                        proc_started_of=lambda pid: started)
    assert alive is True


def test_running_record_with_recycled_pid_is_not_alive():
    recycled = datetime(2026, 10, 10, 12, 0).timestamp()
    alive, note = _verdict(_record(), pid_check=lambda pid: True,
                           proc_started_of=lambda pid: recycled)
    assert alive is False and "supervisor record stale" in note


def test_running_record_with_dead_pid_but_fresh_resume_log_is_alive():
    alive, _ = _verdict(_record(), log_fresh=lambda: True)
    assert alive is True


def test_every_collaborator_failing_is_not_a_crash():
    def boom(*a, **k):
        raise OSError("no process table")
    alive, note = _verdict(_record(), pid_check=boom, proc_started_of=boom,
                           log_fresh=boom)
    assert alive is False and "supervisor record stale" in note
