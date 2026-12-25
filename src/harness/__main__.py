"""Check or run the news agents.

    python -m src.harness check
    python -m src.harness run AGENT [AGENT OPTIONS ...]
"""
import argparse
import importlib
import json
import logging
import sys
import time
from datetime import datetime, timezone

from src.agent.memory import ROOT, read_state
from src.harness import trace

AGENTS = {
    "news_radar": "src.agent.news_radar",
    "trending_radar": "src.agent.trending_radar",
    "cambodia_brief": "src.agent.cambodia_brief",
    "channel_digest": "src.agent.channel_digest",
    "visual_news": "src.agent.visual_news",
    "private_trends": "src.agent.private_trends",
    "scheduled_reviews": "src.agent.scheduled_reviews",
    "radar_bot": "src.api.radar_bot",
}
RUNS = ROOT / "out" / "runs"


def check():
    problems = []
    for path in sorted((ROOT / "data").glob("*.json")):
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except ValueError as error:
            problems.append(f"data/{path.name}: {error}")
    for path in sorted((ROOT / "state").glob("*.json")):
        try:
            read_state(path)
        except ValueError as error:
            problems.append(f"state/{path.name}: {error}")
    for name, module in AGENTS.items():
        try:
            if not callable(getattr(importlib.import_module(module), "main", None)):
                problems.append(f"{name}: no main()")
        except Exception as error:
            problems.append(f"{name}: import failed ({type(error).__name__})")
    return problems


def run(name, args):
    module = importlib.import_module(AGENTS[name])
    sys.argv = [module.__name__, *args]
    started, clock = datetime.now(timezone.utc), time.monotonic()
    error = None
    trace.start()
    try:
        code = module.main() or 0
    except SystemExit as exit:
        if exit.code is None or isinstance(exit.code, int):
            code = exit.code or 0
        else:
            print(exit.code, file=sys.stderr)
            code, error = 1, "SystemExit"
    except Exception as exc:
        logging.exception("%s failed", name)
        code, error = 1, type(exc).__name__
    finally:
        recorded = trace.stop()
    trace.save(RUNS / f"{name}.json", {
        "agent": name, "args": args, "started": started.isoformat(),
        "seconds": round(time.monotonic() - clock, 3), "exit_code": code,
        "error": error, **recorded,
    })
    return code


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m src.harness", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="Validate data, delivery history and agent imports")
    runner = commands.add_parser("run", help="Run one agent and save out/runs/AGENT.json")
    runner.add_argument("agent", choices=AGENTS)
    runner.add_argument("args", nargs=argparse.REMAINDER)
    options = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    if options.command == "run":
        return run(options.agent, options.args)
    problems = check()
    for problem in problems:
        print(f"FAIL {problem}")
    print(f"{len(AGENTS)} agents checked, {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
