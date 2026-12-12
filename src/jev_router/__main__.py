"""python -m jev_router serve [port]               start the local server the Claude Code mod talks to
python -m jev_router decide "<prompt>" [tier]     ask the judge about one prompt and print the decision
python -m jev_router models                        which models the sessions ran, and how the router treats each
python -m jev_router models prompt [id ...]       a research prompt for Claude about models the router has not seen
python -m jev_router models add <id> <tier> [note]  classify a model yourself (light|standard|heavy|unmanaged)
python -m jev_router models accept                review and merge models.proposed.toml (Claude's proposal)
python -m jev_router demo                         offline demo: five sample prompts, no key, no network
python -m jev_router --version
"""

from __future__ import annotations

import json
import sys

from jev_core import JudgeError, __version__, default_judge
from jev_core.config import var_path

from . import models
from .policy import route
from .redact import redact
from .server import DEFAULT_PORT, clip, serve


def _demo() -> int:
    """Route a few sample prompts with a keyword-driven fake judge, to show what the output looks like."""
    from .demo import run_demo

    return run_demo()


def _models(args: list[str]) -> int:
    var = var_path()
    if args[:1] == ["prompt"]:
        ids = args[1:] or [m["id"] for m in models.seen_report(var) if m["source"] == "unknown"]
        if not ids:
            print("No unknown models seen. Pass a model id to research one anyway.")
            return 0
        print(models.research_prompt(ids))
        return 0
    if args[:1] == ["add"]:
        if len(args) < 3:
            print("usage: models add <id> <light|standard|heavy|unmanaged> [note]")
            return 2
        try:
            path = models.add_model(args[1], args[2], " ".join(args[3:]))
        except ValueError as err:
            print(err)
            return 2
        print(f"saved {args[1]} as {args[2]} in {path}")
        return 0
    if args[:1] == ["accept"]:
        new_models, new_tiers, errors = models.read_proposal()
        if errors:
            print("Proposal not accepted:\n  " + "\n  ".join(errors))
            return 1
        for mid, e in new_models.items():
            print(f"  model {mid}: {e['tier']}  {e.get('note', '')}")
        for tier, e in new_tiers.items():
            print(f"  tier {tier} now switches to {e['model']} (effort {e['effort']})")
        if "--yes" not in args:
            print("Read the lines above and the sources in the notes. If they look right: models accept --yes")
            return 0
        path, errors = models.accept_proposal()
        if errors:
            print("\n".join(errors))
            return 1
        models.proposal_path().unlink(missing_ok=True)
        print(f"merged into {path}")
        return 0
    if args:
        print(__doc__)
        return 2
    rows = models.seen_report(var)
    reg_models, reg_tiers, reg_err = models.load_registry()
    print(f"registry: {models.registry_path()} ({len(reg_models)} models, {len(reg_tiers)} tier overrides)")
    if reg_err:
        print(f"  PROBLEM, ignored: {reg_err}")
    if not rows:
        print("No models seen yet: the router records the model each session runs.")
    for m in rows:
        label = m["tier"] or ("unmanaged" if m["source"] == "registry" else "UNKNOWN (suggestion only)")
        print(f"  {m['id']:<28} {label:<26} via {m['source']:<8} last seen {m['last_seen']}  {m['note']}")
    if any(m["source"] == "unknown" for m in rows):
        print("Unknown models: `models prompt` gives Claude a research task, `models add <id> <tier>` decides by hand.")
    return 0


def main(argv: list[str]) -> int:
    cmd = argv[:1]
    if cmd in (["--version"], ["-V"], ["version"]):
        print(f"jev_router {__version__}")
        return 0
    if cmd in (["-h"], ["--help"], ["help"]):
        print(__doc__)
        return 0
    if cmd == ["serve"]:
        try:
            port = int(argv[1]) if len(argv) > 1 else DEFAULT_PORT
        except ValueError:
            print(f"port must be a number, got {argv[1]!r}")
            return 2
        try:
            serve(port)
        except JudgeError as err:
            print(f"cannot start: {err}\nRun `python -m jev_core check` to see what is missing.")
            return 1
        except OSError as err:
            print(f"cannot listen on 127.0.0.1:{port}: {err}\nIs another jev_router already running? Try another port.")
            return 1
        except KeyboardInterrupt:
            return 0
        return 0
    if cmd == ["decide"] and len(argv) > 1:
        try:
            prompt = clip(redact(argv[1])[0])  # same as the server: nothing leaves unredacted
            decision, verdict = route(default_judge(tag="router-cli"), prompt, argv[2] if len(argv) > 2 else None)
        except JudgeError as err:
            print(f"FAILED (would fail open): {err}")
            return 1
        print(json.dumps({**decision.to_dict(), "judge_ms": verdict.latency_ms, "cached": verdict.cached}, indent=2))
        return 0
    if cmd == ["models"]:
        return _models(argv[1:])
    if cmd == ["demo"]:
        return _demo()
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
