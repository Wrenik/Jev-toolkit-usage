"""Read the toolkit's own logs and servers for the dashboard. Read-only: nothing here writes or changes anything."""

from __future__ import annotations

import json
import time
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from jev_core.config import load_env, var_path

TAIL_BYTES = 3_000_000  # the newest ~3 MB of a log is plenty for a dashboard

# name -> (port, header, what it is). The router and the context tool share one server on 8765.
SERVERS: dict[str, tuple[int, str, str]] = {
    "router+context": (8765, "X-Jev-Router", "model/effort router and the context server (one shared server)"),
    "scanner": (8766, "X-Jev-Scan", "prompt-injection scanner"),
    "monitor": (8767, "X-Jev-Monitor", "agent monitor"),
}

LOGS = {
    "judge": "judge-log.jsonl",
    "router": "router-log.jsonl",
    "context": "context-advice.jsonl",
    "scanner": "scan-log.jsonl",
    "monitor": "monitor-log.jsonl",
    "factcheck": "factcheck-rounds.jsonl",
    "sources": "sources-rounds.jsonl",
    "sources_filter": "sources-filter-log.jsonl",
    "sources_hook": "sources-hook.jsonl",
}


def tail_jsonl(path: Path, limit: int = 300) -> list[dict[str, Any]]:
    """The newest `limit` records, oldest first. Unreadable or half-written lines are skipped."""
    try:
        size = path.stat().st_size
        with path.open("rb") as f:
            f.seek(max(0, size - TAIL_BYTES))
            raw = f.read().decode("utf-8", errors="replace")
    except OSError:
        return []
    lines = raw.splitlines()
    if size > TAIL_BYTES:
        lines = lines[1:]  # the first line is cut
    out: list[dict[str, Any]] = []
    for line in lines[-limit:]:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out


def count_lines(path: Path) -> int:
    try:
        with path.open("rb") as f:
            return sum(1 for _ in f)
    except OSError:
        return 0


def probe(port: int, header: str) -> dict[str, Any]:
    """GET /health on a local tool server. Never raises."""
    req = urllib.request.Request(f"http://127.0.0.1:{port}/health", headers={header: "1"})
    try:
        with urllib.request.urlopen(req, timeout=0.4) as resp:  # noqa: S310 (fixed 127.0.0.1 URL)
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
        return {"up": True, "health": body if isinstance(body, dict) else {}}
    except Exception:  # noqa: BLE001
        return {"up": False, "health": {}}


def tools_of(rec: dict[str, Any]) -> list[str]:
    """Which tools asked in one judge call: the `tool.` prefixes of a joint call, else the log's tag."""
    prefixes = sorted({k.split(".", 1)[0] for k in (rec.get("questions") or {}) if "." in k})
    if prefixes:
        return prefixes
    tag = str(rec.get("tag") or "unknown")
    if tag == "shared":  # a solo call on the shared server carries no prefix; the question names say who asked
        names = set(rec.get("questions") or {})
        if names & {"complexity", "mechanical", "deep"}:
            return ["router"]
        if names & {"continue", "needed", "closure"}:
            return ["context"]
    return [tag]


def judge_requests(var: Path, limit: int = 200) -> list[dict[str, Any]]:
    out = []
    for i, rec in enumerate(tail_jsonl(var / LOGS["judge"], limit)):
        tools = tools_of(rec)
        rec["_tools"] = tools
        rec["_joint"] = len(tools) > 1
        rec["_n"] = i
        out.append(rec)
    return list(reversed(out))  # newest first


def _day(ts: str | None) -> str:
    return (ts or "")[:10]


def judge_stats(recs: list[dict[str, Any]]) -> dict[str, Any]:
    today = time.strftime("%Y-%m-%d")
    calls = [r for r in recs]
    ok = [r for r in calls if "error" not in r]
    lat = sorted(r.get("latency_ms") or 0 for r in ok if not r.get("cached"))
    return {
        "calls": len(calls),
        "today": sum(1 for r in calls if _day(r.get("ts")) == today),
        "errors": len(calls) - len(ok),
        "cached": sum(1 for r in ok if r.get("cached")),
        "joint": sum(1 for r in calls if r.get("_joint")),
        "cost_usd": round(sum(r.get("cost_usd") or 0 for r in ok), 6),
        "tokens": sum(r.get("input_tokens") or 0 for r in ok),
        "median_ms": lat[len(lat) // 2] if lat else None,
        "by_tool": dict(Counter(t for r in calls for t in r["_tools"])),
        "models": dict(Counter(str(r.get("model")) for r in ok)),
    }


def last_ts(recs: list[dict[str, Any]]) -> str | None:
    for r in reversed(recs):
        if r.get("ts"):
            return str(r["ts"])
    return None


def overview(var: Path) -> dict[str, Any]:
    env = load_env(project=False)
    with ThreadPoolExecutor(max_workers=len(SERVERS)) as pool:  # a refused connection can take over a second on Windows
        probed = dict(zip(SERVERS, pool.map(lambda v: probe(v[0], v[1]), SERVERS.values()), strict=True))
    servers = {name: {"port": port, "what": what, **probed[name]} for name, (port, _h, what) in SERVERS.items()}
    judge = judge_requests(var, 1000)
    logs = {}
    for key, fname in LOGS.items():
        p = var / fname
        recs = tail_jsonl(p, 50) if p.exists() else []
        logs[key] = {
            "file": fname,
            "exists": p.exists(),
            "lines": count_lines(p) if p.exists() else 0,
            "last": last_ts(recs),
        }
    return {
        "now": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "var": str(var),
        "judge_kind": env.get("JEV_JUDGE", "jev"),
        "has_key": bool(env.get("TYPESAFE_API_KEY")),  # whether, never the value
        "log_state": env.get("JEV_LOG_STATE", "").lower() in ("on", "1", "true", "yes"),
        "servers": servers,
        "models": _models(var),
        "judge": judge_stats(judge),
        "logs": logs,
    }


def _models(var: Path) -> list[dict[str, Any]]:
    try:
        from jev_router.models import seen_report

        return seen_report(var)
    except Exception:  # noqa: BLE001 (the router package is optional for the dashboard)
        return []


def log_records(var: Path, key: str, limit: int = 200) -> list[dict[str, Any]]:
    if key == "judge":
        return judge_requests(var, limit)
    fname = LOGS.get(key)
    if not fname:
        return []
    return list(reversed(tail_jsonl(var / fname, limit)))


def default_var() -> Path:
    return var_path(project=False)
