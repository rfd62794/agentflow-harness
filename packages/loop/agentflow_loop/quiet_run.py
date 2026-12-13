"""Run a command and print only a short summary of its test output."""

from __future__ import annotations

import argparse
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

MAX_IDS = 8
TAIL_ON_UNPARSED = 5

_PYTEST_SUMMARY = re.compile(
    r"^=*\s*((?:\d+ (?:passed|failed|errors?|skipped|xfailed|xpassed|deselected|"
    r"warnings?|rerun|subtests? passed|subtests? failed|subtests? skipped)(?:, )?)+)"
    r"\s+in\s+([\d.]+)s", re.MULTILINE)
_PYTEST_FAILED = re.compile(r"^(?:FAILED|ERROR) (\S.*?)(?: - .*)?$", re.MULTILINE)


_VITEST = re.compile(r"^\s*Tests\s+((?:\d+ \w+(?: \| )?)+)", re.MULTILINE)
_VITEST_FAILED = re.compile(r"^\s*(?:FAIL|×|✗)\s+(\S+.*?)(?:\s+\d+ms)?$", re.MULTILINE)
_JEST = re.compile(r"^Tests:\s+(.+?), (\d+) total", re.MULTILINE)
_TAP = re.compile(r"^# (pass|fail|skipped|todo|cancelled) (\d+)$", re.MULTILINE)
_TAP_FAILED = re.compile(r"^not ok \d+ - (.+)$", re.MULTILINE)
_CARGO = re.compile(r"^test result: \w+\. (\d+) passed; (\d+) failed; (\d+) ignored", re.MULTILINE)
_CARGO_FAILED = re.compile(r"^---- (\S+) stdout ----$", re.MULTILINE)
_TSC = re.compile(r"^Found (\d+) errors?", re.MULTILINE)

_WORDS = {"error": "errors", "warning": "warnings", "ignored": "skipped",
          "todo": "skipped", "cancelled": "failed", "pass": "passed",
          "fail": "failed"}


def _bump(counts: dict, word: str, n: int) -> None:
    word = _WORDS.get(word, word)
    counts[word] = counts.get(word, 0) + n


def summarize(text: str) -> tuple[dict, list[str], str]:
    counts: dict = {}
    failed: list[str] = []
    tool = ""
    summaries = list(_PYTEST_SUMMARY.finditer(text))
    for m in summaries[-1:]:
        tool = "pytest"
        for part in m.group(1).split(","):
            bits = part.strip().split(" ", 1)
            if len(bits) == 2 and bits[0].isdigit():
                _bump(counts, bits[1].strip(), int(bits[0]))
    if tool:
        failed += _PYTEST_FAILED.findall(text)
    m = _VITEST.search(text)
    if m and not tool:
        tool = "vitest"
        for part in m.group(1).split("|"):
            bits = part.strip().split(" ", 1)
            if len(bits) == 2 and bits[0].isdigit():
                _bump(counts, bits[1].strip(), int(bits[0]))
        failed += [f.strip() for f in _VITEST_FAILED.findall(text)]
    m = _JEST.search(text)
    if m and not tool:
        tool = "jest"
        for part in m.group(1).split(","):
            bits = part.strip().split(" ", 1)
            if len(bits) == 2 and bits[0].isdigit():
                _bump(counts, bits[1].strip(), int(bits[0]))
    taps = _TAP.findall(text)
    if taps and not tool:
        tool = "tap"
        for word, n in taps:
            _bump(counts, word, int(n))
        failed += _TAP_FAILED.findall(text)
    cargo = _CARGO.findall(text)
    if cargo and not tool:
        tool = "cargo"
        for p, f, i in cargo:
            _bump(counts, "passed", int(p))
            _bump(counts, "failed", int(f))
            _bump(counts, "skipped", int(i))
        failed += _CARGO_FAILED.findall(text)
    m = _TSC.search(text)
    if m and not tool:
        tool = "tsc"
        _bump(counts, "errors", int(m.group(1)))
    seen, ids = set(), []
    for f in failed:
        if f not in seen:
            seen.add(f)
            ids.append(f)
    return counts, ids, tool


def _dur(seconds: float) -> str:
    seconds = round(seconds)
    return f"{seconds // 60}m{seconds % 60:02d}s" if seconds >= 60 else f"{seconds}s"


def read_known(path: str | None) -> set | None:
    if not path:
        return set()
    try:
        return {ln.strip() for ln in Path(path).read_text(encoding="utf-8").splitlines()
                if ln.strip() and not ln.startswith("#")}
    except OSError:
        return None


def render(rc: int, seconds: float, text: str, log: str, known: set | None = None,
           label: str = "") -> list[str]:
    counts, ids, tool = summarize(text)
    state = "ok" if rc == 0 else "fail"
    order = ("passed", "failed", "errors", "skipped", "xfailed", "xpassed", "deselected")
    shown = " ".join(f"{k}={counts[k]}" for k in order if k in counts) or "counts=?"
    head = f"RUN {state} exit={rc} {_dur(seconds)}"
    if label:
        head += f" {label}"
    if tool:
        head += f" {tool}"
    line = f"{head} {shown}"
    out_ids = ids
    if known is not None and known:
        new = [i for i in ids if i not in known]
        failed_n = counts.get("failed", 0) + counts.get("errors", 0)
        if len(ids) >= failed_n:
            shown_new = str(len(new))
        else:
            shown_new = f">={len(new)}" if new else "?"
        line += f" known_red={len(ids) - len(new)} new={shown_new}"
        out_ids = new
    line += f" log={log}"
    lines = [line]
    for fid in out_ids[:MAX_IDS]:
        lines.append(f"- {fid}")
    if len(out_ids) > MAX_IDS:
        lines.append(f"- (+{len(out_ids) - MAX_IDS} more in log)")
    if rc != 0 and not counts:
        tail = [ln[:200] for ln in text.rstrip().splitlines()[-TAIL_ON_UNPARSED:]]
        lines += [f"| {ln}" for ln in tail]
    return lines


def default_log() -> str:
    root = Path(os.environ.get("AGENTFLOW_QUIET_DIR") or
                Path(tempfile.gettempdir()) / "agentflow-quiet")
    root.mkdir(parents=True, exist_ok=True)
    fd, path = tempfile.mkstemp(prefix=time.strftime("run-%Y%m%d-%H%M%S-"),
                                suffix=".log", dir=root)
    os.close(fd)
    return path


def _kill_tree(proc: subprocess.Popen) -> None:
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                           capture_output=True, check=False, creationflags=_NO_WINDOW)
    except (OSError, ProcessLookupError):
        pass
    try:
        proc.kill()
    except OSError:
        pass


_STOP_SIGNALS = tuple(getattr(signal, n) for n in ("SIGTERM", "SIGINT", "SIGHUP")
                      if hasattr(signal, n))


def _on_stop(proc: subprocess.Popen) -> dict:
    def handler(signum, _frame):
        _kill_tree(proc)
        raise SystemExit(128 + signum)
    old = {}
    try:
        for sig in _STOP_SIGNALS:
            old[sig] = signal.signal(sig, handler)
    except ValueError:
        pass
    return old


def execute(cmd: list[str], log: str, timeout: float | None = None) -> tuple[int, float, str]:
    start = time.monotonic()
    Path(log).parent.mkdir(parents=True, exist_ok=True)
    with open(log, "w", encoding="utf-8", errors="replace") as fh:
        try:
            proc = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT,
                                    start_new_session=(os.name == "posix"),
                                    creationflags=_NO_WINDOW)
        except OSError as exc:
            proc = None
            rc = 127
            fh.write(f"\nquiet: cannot start {cmd[0]!r}: {exc}\n")
        if proc is not None:
            old = _on_stop(proc)
            try:
                rc = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                _kill_tree(proc)
                proc.wait()
                rc = 124
                fh.flush()
                fh.write(f"\nquiet: timed out after {timeout}s\n")
            finally:
                if os.name == "posix":
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except OSError:
                        pass
                elif proc.poll() is None:
                    _kill_tree(proc)
                for sig, h in old.items():
                    signal.signal(sig, h)
    seconds = time.monotonic() - start
    return rc, seconds, Path(log).read_text(encoding="utf-8", errors="replace")


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--log", default=None, help="log file (default: a new file under "
                                               "$AGENTFLOW_QUIET_DIR or the temp dir)")
    p.add_argument("--known", default=None, metavar="FILE",
                   help="failing ids known red on the base, one per line")
    p.add_argument("--label", default="", help="a short tag for the line, e.g. tier=fast")
    p.add_argument("--timeout", type=float, default=None, help="seconds; exit 124 on expiry")
    p.add_argument("command", nargs=argparse.REMAINDER,
                   help="the command to run, after --")


def run(args) -> int:
    cmd = list(args.command or [])
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        print("usage: agentflow quiet [--known FILE] [--log FILE] -- <command...>")
        return 2
    log = args.log or default_log()
    rc, seconds, text = execute(cmd, log, args.timeout)
    known = read_known(args.known) if args.known else None
    for line in render(rc, seconds, text, log, known, args.label):
        print(line)
    if args.known and known is None:
        print(f"WARN quiet: cannot read --known {args.known}; no known_red/new split")
    return rc


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="quiet_run", description=__doc__.splitlines()[0])
    add_arguments(p)
    return run(p.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
