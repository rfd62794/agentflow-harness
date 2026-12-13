"""Classify leftover processes and worktrees before reclaiming them."""

from __future__ import annotations

import json
from pathlib import Path

CATALOG_PATH = Path(__file__).with_name("reclaim_apps.json")

SYSTEM_NAMES = {"system", "smss.exe", "csrss.exe", "wininit.exe", "services.exe",
                "lsass.exe", "svchost.exe", "winlogon.exe", "dwm.exe",
                "explorer.exe", "fontdrvhost.exe"}
DRIVER_NAMES = {"chromedriver.exe", "geckodriver.exe", "msedgedriver.exe"}
DRIVER_CMDLINE = ("playwright",)
AUTOMATION_FLAGS = ("--remote-debugging-port", "--remote-debugging-pipe",
                    "--enable-automation", "--headless", "--test-type")
HARNESS_NEEDLES = ("agentflow", "directive_queue_mcp", "directive-queue",
                   "devin_cli_mcp", "mcp", "pytest", "verify", "dispatch",
                   ".worktrees")
AGENT_NEEDLES = ("claude", "devin")


def load_catalog() -> list[dict]:
    data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    return list(data.get("apps") or [])


def _apps(catalog) -> list[dict]:
    if isinstance(catalog, dict):
        return list(catalog.get("apps") or [])
    return list(catalog or [])


def build_index(rows) -> dict:
    by_pid: dict[int, dict] = {}
    for r in rows:
        try:
            by_pid[int(r["pid"])] = r
        except (TypeError, ValueError, KeyError):
            continue
    children: dict[int, list[int]] = {}
    for pid, r in by_pid.items():
        try:
            ppid = int(r.get("ppid") or 0)
        except (TypeError, ValueError):
            continue
        if ppid and ppid != pid and ppid in by_pid:
            children.setdefault(ppid, []).append(pid)
    return {"by_pid": by_pid, "children": children}


def ancestors(pid: int, index: dict) -> list[int]:
    out, seen = [], {int(pid)}
    cur = index["by_pid"].get(pid)
    while cur is not None:
        try:
            ppid = int(cur.get("ppid") or 0)
        except (TypeError, ValueError):
            break
        if not ppid or ppid in seen:
            break
        seen.add(ppid)
        out.append(ppid)
        cur = index["by_pid"].get(ppid)
    return out


def _name(row: dict) -> str:
    return str(row.get("name") or "").lower()


def _noncat_root(pid: int, by_pid: dict) -> int:
    root, seen = pid, {pid}
    cur = by_pid.get(pid)
    while cur is not None:
        try:
            ppid = int(cur.get("ppid") or 0)
        except (TypeError, ValueError):
            break
        parent = by_pid.get(ppid)
        if not ppid or ppid in seen or parent is None \
                or _name(parent) in SYSTEM_NAMES:
            break
        seen.add(ppid)
        root = ppid
        cur = parent
    return root


def group_trees(rows, catalog) -> list[dict]:
    index = build_index(rows)
    by_pid, children = index["by_pid"], index["children"]
    apps = _apps(catalog)
    exe_app = {}
    for app in apps:
        for exe in app.get("exes") or []:
            exe_app[str(exe).lower()] = app
    roots: dict[int, dict] = {}
    for r in by_pid.values():
        app = exe_app.get(_name(r))
        if app is None:
            continue
        pid = int(r["pid"])
        if any(exe_app.get(_name(by_pid[a])) is app
               for a in ancestors(pid, index) if a in by_pid):
            continue
        roots[pid] = app
    groups: list[dict] = []
    member: dict[int, dict] = {}
    for pid, app in roots.items():
        g = {"app": app["id"], "label": str(app.get("label") or app["id"]),
             "entry": app, "root_pid": pid, "roots": [pid], "pids": []}
        groups.append(g)
        member[pid] = g
    for pid, g in ((p, member[p]) for p in list(member)):
        stack = list(children.get(pid, ()))
        while stack:
            c = stack.pop()
            if c in member:
                continue
            member[c] = g
            stack.extend(children.get(c, ()))
    noncat: dict[str, dict] = {}
    for r in by_pid.values():
        pid = int(r["pid"])
        if pid in member:
            continue
        root = _noncat_root(pid, by_pid)
        label = str(by_pid.get(root, r).get("name") or "unknown")
        key = label.lower()
        g = noncat.get(key)
        if g is None:
            g = noncat[key] = {"app": None, "label": label, "entry": None,
                               "root_pid": root, "roots": [], "pids": []}
        if root not in g["roots"]:
            g["roots"].append(root)
        member[pid] = g
    for g in (*groups, *noncat.values()):
        g["pids"] = sorted(p for p, grp in member.items() if grp is g)
        g["count"] = len(g["pids"])
        g["mb"] = round(sum(float(by_pid[p].get("rss_mb") or 0.0)
                            for p in g["pids"] if p in by_pid), 1)
    return groups + list(noncat.values())


def verdict(group: dict, ctx: dict) -> tuple[str, str]:
    index = ctx["index"]
    by_pid = index["by_pid"]
    self_chain = set(ctx.get("self_chain") or ())
    rows = [by_pid[p] for p in group["pids"] if p in by_pid]
    if self_chain & set(group["pids"]):
        return "leave", "in this session's own ancestor chain"
    for root in group.get("roots") or [group["root_pid"]]:
        for a in ancestors(root, index):
            arow = by_pid.get(a)
            if arow is None:
                continue
            aname = _name(arow)
            acmd = str(arow.get("cmdline") or "").lower()
            if aname in DRIVER_NAMES or any(n in acmd for n in DRIVER_CMDLINE):
                return "leave", (f"descends from {arow.get('name')} (pid {a}): "
                                 "an automation job, not a user app")
            if any(n in acmd for n in HARNESS_NEEDLES):
                return "leave", (f"descends from {arow.get('name')} (pid {a}): "
                                 "an AgentFlow, MCP, verify or dispatch process")
    for r in rows:
        cmd = str(r.get("cmdline") or "").lower()
        if any(f in cmd for f in AUTOMATION_FLAGS):
            return "leave", "launched with automation flags: a background job's browser"
    if any(r.get("cmdline") is None for r in rows):
        return "leave", "command line or owner unreadable (elevated or another account)"
    for r in rows:
        parent = by_pid.get(int(r.get("ppid") or 0))
        if _name(r) in SYSTEM_NAMES or (parent is not None
                                      and _name(parent) == "services.exe"):
            return "leave", "Windows service or system process"
    for r in rows:
        cmd = str(r.get("cmdline") or "").lower()
        if cmd and any(n in cmd for n in HARNESS_NEEDLES):
            return "leave", "AgentFlow, MCP, verify or dispatch process"
    for r in rows:
        cmd = str(r.get("cmdline") or "").lower()
        if any(n in _name(r) or n in cmd for n in AGENT_NEEDLES):
            return "leave", "Claude/Devin process tree: reported, never closed by this tool"
    entry = group.get("entry")
    if entry is None:
        return "leave", "not in the reclaim catalog"
    if entry.get("unsaved_risk"):
        return "ask", "possible unsaved work"
    return "closeable", "catalog app, no unsaved-work risk"


def classify(rows, catalog, self_chain=()) -> list[dict]:
    ctx = {"self_chain": set(self_chain or ()), "index": build_index(rows)}
    groups = group_trees(rows, catalog)
    for g in groups:
        g["verdict"], g["reason"] = verdict(g, ctx)
    return groups
