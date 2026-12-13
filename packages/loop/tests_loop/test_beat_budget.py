import threading
import time

import pytest

from agentflow_loop import beat_budget


def test_fast_tasks_all_return_in_input_order():
    out = beat_budget.run_sources(
        {"b": lambda: 2, "a": lambda: 1},
        beat_budget.Budget(total_s=5, per_source_s=5))
    assert list(out) == ["b", "a"]
    assert out["a"].ok and out["a"].value == 1
    assert out["b"].ok and out["b"].value == 2
    assert not out["a"].timed_out and not out["a"].error


def test_a_blocked_task_times_out_without_delaying_the_others():
    never = threading.Event()
    t0 = time.monotonic()
    out = beat_budget.run_sources(
        {"fast": lambda: "ok", "stuck": lambda: never.wait()},
        beat_budget.Budget(total_s=5, per_source_s=0.2))
    assert time.monotonic() - t0 < 5
    assert out["fast"].ok and out["fast"].value == "ok"
    assert out["stuck"].timed_out and not out["stuck"].ok
    assert out["stuck"].error is None
    assert out["stuck"].limit_s == 0.2


def test_the_total_budget_caps_the_wait_when_several_tasks_hang():
    never = threading.Event()
    t0 = time.monotonic()
    out = beat_budget.run_sources(
        {"a": lambda: never.wait(), "b": lambda: never.wait(),
         "c": lambda: never.wait()},
        beat_budget.Budget(total_s=0.2, per_source_s=60))
    assert time.monotonic() - t0 < 5
    assert all(out[n].timed_out for n in ("a", "b", "c"))


def test_a_zero_total_waits_for_everything():
    done = threading.Event()

    def slow():
        done.wait(0.3)
        return "finished"

    out = beat_budget.run_sources(
        {"only": slow}, beat_budget.Budget(total_s=0, per_source_s=5))
    assert out["only"].ok and out["only"].value == "finished"


def test_no_bounds_at_all_waits_forever():
    done = threading.Event()

    def slow():
        done.wait(0.2)
        return "all"

    out = beat_budget.run_sources(
        {"only": slow}, beat_budget.Budget(total_s=0, per_source_s=0))
    assert out["only"].ok and out["only"].value == "all"


def test_a_raising_task_is_not_ok():
    def boom():
        raise RuntimeError("gh down")

    out = beat_budget.run_sources(
        {"bad": boom, "fine": lambda: 1},
        beat_budget.Budget(total_s=5, per_source_s=5))
    assert not out["bad"].ok and not out["bad"].timed_out
    assert isinstance(out["bad"].error, RuntimeError)
    assert "gh down" in str(out["bad"].error)
    assert out["fine"].ok


def test_from_env_reads_the_two_budget_names():
    env = {"AGENTFLOW_BEAT_DIGEST_BUDGET_S": "45",
           "AGENTFLOW_BEAT_DIGEST_SOURCE_TIMEOUT_S": "12.5"}
    budget = beat_budget.Budget.from_env(env)
    assert budget.total_s == 45 and budget.per_source_s == 12.5


def test_from_env_falls_back_on_malformed_values():
    budget = beat_budget.Budget.from_env(
        {"AGENTFLOW_BEAT_DIGEST_BUDGET_S": "soon",
         "AGENTFLOW_BEAT_DIGEST_SOURCE_TIMEOUT_S": ""})
    assert budget == beat_budget.Budget()


def test_from_env_uses_defaults_when_absent():
    assert beat_budget.Budget.from_env({}) == beat_budget.Budget(90, 60)


def test_fan_out_keeps_input_order_regardless_of_finish_order():
    gate = threading.Event()

    def work(i):
        if i == 0:
            gate.wait(0.2)
        return i * 10

    assert beat_budget.fan_out([0, 1, 2], work, workers=3) == [0, 10, 20]


def test_fan_out_reraises_the_first_exception():
    def work(i):
        if i == "bad":
            raise ValueError("repo B failed")
        return i

    with pytest.raises(ValueError, match="repo B failed"):
        beat_budget.fan_out(["ok1", "bad", "ok2"], work, workers=3)


def test_fan_out_caps_its_workers():
    lock = threading.Lock()
    live = {"now": 0, "peak": 0}

    def work(i):
        with lock:
            live["now"] += 1
            live["peak"] = max(live["peak"], live["now"])
        time.sleep(0.05)
        with lock:
            live["now"] -= 1
        return i

    got = beat_budget.fan_out(list(range(20)), work, workers=8)
    assert got == list(range(20))
    assert 1 < live["peak"] <= 8
