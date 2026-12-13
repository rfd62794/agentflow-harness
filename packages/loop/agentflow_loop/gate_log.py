"""Record gate decisions."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

FILE_NAME = "gate-log.json"


def _path(state_dir) -> Path:
    return Path(state_dir) / FILE_NAME


def _load(state_dir) -> dict:
    try:
        data = json.loads(_path(state_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return dict(data) if isinstance(data, dict) else {}


def _save(state_dir, states: dict) -> None:
    path = _path(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".gate-log-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(states, handle)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def note(state_dir, key, state, log) -> bool:
    changed = True
    try:
        states = _load(state_dir)
        if states.get(key) == state:
            changed = False
        else:
            states[key] = state
            _save(state_dir, states)
    except Exception:
        changed = True
    if changed:
        try:
            log(f"{key}: {state}")
        except Exception:
            pass
    return changed


def clear(state_dir, key) -> None:
    try:
        states = _load(state_dir)
        if key in states:
            states.pop(key)
            _save(state_dir, states)
    except Exception:
        pass
