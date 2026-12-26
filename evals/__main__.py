"""Offline and optional live evaluation suite for Khmer tech news gates.

    python -m evals
    python -m evals --live --models claude-sonnet,gemini-pro,codex
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from src.agent import private_trends
from src.harness import trace
from src.models.openrouter import PRESETS
from src.prompts.khmer import REVIEW, VERIFY, WRITE

ROOT = Path(__file__).resolve().parent.parent
CASES_PATH = Path(__file__).resolve().parent / "cases.json"
OUTPUT_PATH = ROOT / "out" / "runs" / "evals.json"


def load_cases(path=CASES_PATH):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def build_row(article):
    published = datetime.fromisoformat(article["published"])
    if published.tzinfo is None:
        published = published.replace(tzinfo=timezone.utc)
    return dict(article, published=published)


def build_evidence(rows, *, brief=True):
    stories = {f"S{index}": row for index, row in enumerate(rows, 1)}
    evidence = {
        label: {
            "id": label,
            "title": row["title"],
            "summary": private_trends.passages(row["summary"]),
            "category": row["category"],
            "brief_requested": brief,
        }
        for label, row in stories.items()
    }
    return stories, evidence


def evaluate_pipeline(stories, evidence, *, brief=True, full=True):
    approved = private_trends.review_drafts(evidence)
    rendered = {}
    for label, verdict in approved.items():
        verified = private_trends.resolve_quotes(verdict, evidence[label]["summary"])
        text = private_trends.render(stories[label], verified, brief=brief, full=full)
        if text:
            rendered[label] = text
    return rendered


def run_case_offline(case):
    row = build_row(case["article"])
    stories, evidence = build_evidence([row], brief=True)
    replies = {
        WRITE: case["write"],
        REVIEW: case["review"],
        VERIFY: case.get("verify", []),
    }

    def fake_model(prompt, data, model_id=None):
        return replies[prompt]

    env = {
        "RADAR_MODEL": "chatgpt",
        "RADAR_REVIEW_MODEL": "chatgpt",
        "RADAR_VERIFY_MODEL": "chatgpt",
    }
    with patch.dict(os.environ, env), patch.object(private_trends, "model", side_effect=fake_model):
        rendered = evaluate_pipeline(stories, evidence, brief=True, full=True)

    actual_pass = "S1" in rendered
    expect_pass = bool(case["expect_pass"])
    return {
        "id": case["id"],
        "expect_pass": expect_pass,
        "actual_pass": actual_pass,
        "matched": actual_pass == expect_pass,
        "reason": case["reason"],
    }


def run_offline(cases_path=CASES_PATH, output_path=OUTPUT_PATH):
    cases = load_cases(cases_path)
    results = [run_case_offline(case) for case in cases]
    total = len(results)
    passed = sum(result["matched"] for result in results)
    accuracy = round(passed / total, 4) if total else 0.0
    report = {
        "mode": "offline",
        "passed": passed,
        "total": total,
        "accuracy": accuracy,
        "results": results,
    }
    trace.save(Path(output_path), report)
    print(f"{'CASE':32} {'EXPECT':6} {'ACTUAL':6} {'MATCH':5} REASON")
    for result in results:
        expect = "PASS" if result["expect_pass"] else "FAIL"
        actual = "PASS" if result["actual_pass"] else "FAIL"
        match = "OK" if result["matched"] else "MISS"
        print(f"{result['id']:32} {expect:6} {actual:6} {match:5} {result['reason']}")
    print(f"\nOffline evals: {passed}/{total} matched ({accuracy * 100:.1f}%)")
    return (0 if passed == total else 1), report


def resolve_model_name(name):
    cleaned = name.strip()
    if cleaned.casefold() in PRESETS:
        return PRESETS[cleaned.casefold()]
    provider, _, model = cleaned.partition("/")
    if not provider or not model or any(char.isspace() for char in cleaned):
        raise ValueError(f"Use a preset or provider/model ID: {name}")
    return cleaned


def run_live(models, cases_path=CASES_PATH, output_path=OUTPUT_PATH):
    if not os.getenv("OPENROUTER_API_KEY", "").strip():
        print("OPENROUTER_API_KEY is required for --live evaluations.", file=sys.stderr)
        return 1, None
    cases = [case for case in load_cases(cases_path) if case.get("expect_pass") is True]
    rows = [build_row(case["article"]) for case in cases]
    stories, evidence = build_evidence(rows, brief=True)
    total_stories = len(stories)
    model_results = []

    for raw_name in models:
        model_id = resolve_model_name(raw_name)
        env = {
            "RADAR_PROVIDER": "openrouter",
            "RADAR_REVIEW_PROVIDER": "openrouter",
            "RADAR_VERIFY_PROVIDER": "",
            "RADAR_MODEL": model_id,
            "RADAR_REVIEW_MODEL": model_id,
            "RADAR_VERIFY_MODEL": "",
        }
        error = None
        rendered = {}
        trace.start()
        try:
            with patch.dict(os.environ, env):
                rendered = evaluate_pipeline(stories, evidence, brief=True, full=True)
        except Exception as exc:
            error = type(exc).__name__
        finally:
            recorded = trace.stop()

        calls = recorded["model_calls"]
        latency = round(sum(call.get("seconds", 0.0) for call in calls), 3)
        prompt_tokens = sum(call.get("prompt_tokens", 0) for call in calls)
        completion_tokens = sum(call.get("completion_tokens", 0) for call in calls)
        passed_stories = len(rendered)
        pass_rate = round(passed_stories / total_stories, 4) if total_stories else 0.0
        model_results.append({
            "model": model_id,
            "passed": passed_stories,
            "total": total_stories,
            "pass_rate": pass_rate,
            "latency_seconds": latency,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
            "quality_gates": recorded["quality_gates"],
            "error": error,
        })

    passed = sum(result["passed"] for result in model_results)
    total = sum(result["total"] for result in model_results)
    accuracy = round(passed / total, 4) if total else 0.0
    report = {
        "mode": "live",
        "passed": passed,
        "total": total,
        "accuracy": accuracy,
        "results": model_results,
    }
    trace.save(Path(output_path), report)
    print(f"{'MODEL':32} {'PASS':7} {'RATE':7} {'LATENCY':9} {'TOKENS':8} ERROR")
    for result in model_results:
        ratio = f"{result['passed']}/{result['total']}"
        rate = f"{result['pass_rate'] * 100:.1f}%"
        latency = f"{result['latency_seconds']:.3f}s"
        err = result["error"] or "-"
        print(f"{result['model']:32} {ratio:7} {rate:7} {latency:9} {result['total_tokens']:<8} {err}")
    return (0 if passed == total and all(r["error"] is None for r in model_results) else 1), report


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m evals", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--live", action="store_true", help="Run expect_pass=true cases against OpenRouter")
    parser.add_argument("--models", default="chatgpt", help="Comma-separated model presets or IDs for --live")
    parser.add_argument("--cases", type=Path, default=CASES_PATH)
    parser.add_argument("--output", type=Path, default=OUTPUT_PATH)
    options = parser.parse_args(argv)
    if options.live:
        models = [name.strip() for name in options.models.split(",") if name.strip()]
        code, _ = run_live(models, options.cases, options.output)
        return code
    code, _ = run_offline(options.cases, options.output)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
