# agentflow-harness

The rules I use to let several coding agents and one person share a work queue
without stepping on each other. This is the portable core of a larger private
harness, exported as a portfolio piece.

## The idea

A task is a markdown file, a *directive*. A small machine-managed block inside it
holds its status: Draft, Queued, Approved, In progress, Review, Done, Blocked or
Superseded. There is no database; the file is the record.

The block is only changed through rules that say who may make which move.
Agents can queue, claim and submit work. Approving it and closing it are decisions
for a person, or for someone a person has explicitly delegated to. A directive can
depend on others, and stays unstartable until they have landed.

## What is here

`packages/core` (`agentflow_core`, pure Python, no dependencies)

| Module | What it does |
| --- | --- |
| `domain.queue_block`, `domain.queue_state` | Read, write and validate the status block; the transition rules |
| `domain.gates` | Which dependencies of a directive are still unmet, including cycles |
| `domain.core_actor`, `domain.overseers`, `domain.identity_rules` | Who is acting and whether to believe it |
| `domain.order`, `domain.subtasks`, `domain.work_order` | Outcomes, checklists and a typed task envelope |
| `domain.repo_exclusion` | Which repositories an install must not touch |
| `hidden_children` | Start subprocesses on Windows without console windows |

`packages/loop` (`agentflow_loop`, independent helpers for an unattended loop)

| Module | What it does |
| --- | --- |
| `report_check` | Rejects an agent's report when the quoted command could not have shown the claim |
| `reviewer_independence` | Makes sure the reviewer is not the same model as the builder |
| `ownership_lease` | Takes back work from an owner that has gone quiet |
| `heavy_lease` | Allows one memory-hungry job at a time |
| `reclaim_classify`, `reconcile_classify` | Decide what to do with leftover worktrees and stale rows |
| `liveness_running`, `beat_budget`, `beat_pool` | Tell whether work is still running; keep each loop pass inside a time budget |
| `quiet_run`, `gate_log` | Run a command with short output; log gate decisions |

## What is not here

This is a library of rules, not a running system: no dispatcher, no scheduler,
no server, no agent launchers. See [LEFT_OUT.md](LEFT_OUT.md).

## Install and test

Needs [uv](https://docs.astral.sh/uv/) and Python 3.12.

```bash
uv sync
uv run pytest -q
```

## Example

```python
from agentflow_core.domain import queue_block as qb

text = qb.apply("# Fix the login page\n", "Queued", "claude", "2026-01-05 09:00", delegates=set)

try:
    qb.apply(text, "Approved", "claude", "2026-01-05 09:01", delegates=set)
except qb.TransitionError as refused:
    print(refused)  # an agent cannot approve its own queued work

text = qb.apply(text, "Approved", "owner-claude", "2026-01-05 09:02", delegates=set)
print(qb.parse(text).status)  # Approved
```

The actor name `owner-claude` stands for an assistant session the owner of the
install is driving in person; dispatched agents never carry it.

## Status

A snapshot for reading and reuse, refreshed from the private repository now and
then. The export strips comments and docstrings from the source; each module
keeps a one-line summary.

MIT licensed. See [LICENSE](LICENSE).
