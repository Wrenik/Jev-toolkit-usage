"""A tiny local HTTP server the Claude Code mod asks before each prompt.

Why a server: starting Python and importing the SDK takes ~0.8 s; a server that
stays up answers in about the time of the Jev call itself.

Security: binds to 127.0.0.1 only, and every request must carry the header
`X-Jev-Router: 1`. A web page in your browser can POST to localhost, but it
cannot add a custom header without a CORS preflight, which this server never
approves, so random sites can't spend your Jev credit. The Host header must name
this server too, which stops DNS rebinding (a site re-pointing its own domain at
127.0.0.1 to look same-origin). Likely secrets are redacted from prompts before
they are sent to the judge (see redact.py).
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any

from jev_core import Judge, JudgeError, default_judge
from jev_core.config import var_path
from jev_core.localserver import GuardedHandler, GuardedServer

from .models import effective_tier_models, record_seen
from .policy import TIERS, route
from .redact import redact

DEFAULT_PORT = 8765
HEADER = "X-Jev-Router"
# Jev reads 64k tokens per request; prompts with huge pastes are cut to head + tail.
MAX_PROMPT_CHARS = 24_000
# Request bodies above this are refused (a prompt is clipped far below it anyway).
MAX_BODY_BYTES = 1_000_000
_SOURCE_DIRS = [Path(__file__).parent, Path(__file__).parent.parent / "jev_core"]


def code_version() -> str:
    """Hash of the router and core source, so a server running old code can be spotted."""
    digest = hashlib.sha256()
    for folder in _SOURCE_DIRS:
        for path in sorted(folder.glob("*.py")):
            digest.update(path.name.encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def clip(prompt: str) -> str:
    if len(prompt) <= MAX_PROMPT_CHARS:
        return prompt
    half = MAX_PROMPT_CHARS // 2
    return prompt[:half] + "\n[... middle omitted ...]\n" + prompt[-half:]


def _int(value: Any) -> int | None:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def handle_route(judge: Judge, body: dict[str, Any], log_path: Path) -> dict[str, Any]:
    prompt = str(body.get("prompt", ""))
    previous = body.get("previous_tier")
    previous = previous if previous in TIERS else None
    started = time.perf_counter()
    record: dict[str, Any] = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
        "prompt_chars": len(prompt),
        "previous_tier": previous,
        "current_model": body.get("current_model"),
        "context_tokens": _int(body.get("context_tokens")),
        "idle_ms": _int(body.get("idle_ms")),
        "mode": body.get("mode"),
    }
    record_seen(log_path.parent, body.get("current_model"))
    forced = body.get("forced_tier")
    # Redact first: clipping first can cut a secret in two, and neither half matches a pattern.
    safe_prompt, redacted = redact(prompt)
    safe_prompt = clip(safe_prompt)
    record["redacted"] = redacted
    try:
        if forced in TIERS:
            # The user typed !light / !standard / !heavy: no judge call.
            target = effective_tier_models()[forced]
            result = {
                "ok": True,
                "tier": forced,
                **target,
                "reason": "forced by user",
                "signals": {},
                "judge_ms": 0,
                "cached": False,
                "cost_usd": 0.0,
            }
        else:
            decision, verdict = route(
                judge,
                safe_prompt,
                previous,
                current_model=body.get("current_model"),
                context_tokens=_int(body.get("context_tokens")),
                idle_ms=_int(body.get("idle_ms")),
            )
            result = {
                "ok": True,
                **decision.to_dict(),
                "judge_ms": verdict.latency_ms,
                "cached": verdict.cached,
                "cost_usd": verdict.cost_usd,
            }
    except JudgeError as err:
        # Fail open: the mod leaves the session as it is.
        result = {"ok": False, "error": f"{type(err).__name__}: {err}"}
    except Exception as err:  # noqa: BLE001
        # A bug here must still answer, not reset the connection.
        result = {"ok": False, "error": f"internal {type(err).__name__}: {err}"}
    result["total_ms"] = round((time.perf_counter() - started) * 1000)
    record.update(result)
    with log_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return result


def make_handler(judge: Judge, log_path: Path) -> type[BaseHTTPRequestHandler]:
    started_version = code_version()

    class Handler(GuardedHandler):
        HEADER = HEADER
        MAX_BODY_BYTES = MAX_BODY_BYTES

        def do_GET(self) -> None:  # noqa: N802 (http.server naming)
            if self.path != "/health":
                self._send(404, {"ok": False})
            elif self._allowed():
                current = code_version()
                self._send(
                    200,
                    {
                        "ok": True,
                        "judge": judge.name,
                        "model": judge.model,
                        "code_version": started_version,
                        "stale": current != started_version,
                    },
                )

        def do_POST(self) -> None:  # noqa: N802
            raw = self._read_body()
            if raw is None or not self._allowed():
                return
            if self.path == "/shutdown":
                self._send(200, {"ok": True})
                # shutdown() waits for serve_forever to stop, so not from this thread.
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            if self.path != "/route":
                self._send(404, {"ok": False})
                return
            try:
                body = json.loads(raw or b"{}")
            except (ValueError, json.JSONDecodeError):
                body = None
            if not isinstance(body, dict):
                self._send(400, {"ok": False, "error": "body must be a JSON object"})
                return
            self._send(200, handle_route(judge, body, log_path))

    return Handler


def serve(port: int = DEFAULT_PORT, var_dir: str | Path | None = None) -> None:
    var_dir = Path(var_dir) if var_dir is not None else var_path(project=False)
    # The mod gives up after 2.5 s and lets the prompt through, so waiting ~20 s here (the adapter's
    # default: 10 s x 2 attempts) only ties up a thread; a late answer is still cached if it arrives.
    judge = default_judge(var_dir=var_dir, tag="router", timeout=4.0, max_retries=0, project_env=False)
    log_path = Path(var_dir) / "router-log.jsonl"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    server = GuardedServer(("127.0.0.1", port), make_handler(judge, log_path))
    print(
        f"jev_router listening on 127.0.0.1:{port} (judge={judge.name}, model={judge.model}, code {code_version()})",
        flush=True,
    )
    server.serve_forever()
