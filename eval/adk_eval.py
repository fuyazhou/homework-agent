"""
ADK-style evaluation runner for the IT Support Agent.

Mirrors the Google Agent Development Kit evaluation workflow:
  - Loads a structured EvalSet from a .test.json file
  - Runs each eval case through the production agent runtime
  - Scores three criteria per case: tool trajectory, ROUGE-1 response match,
    and LLM-as-judge semantic correctness
  - Compares scores to thresholds in test_config.json → PASS / FAIL per case
  - Prints a rich summary table and saves results to JSON

Usage:
    python -m eval.adk_eval
    python -m eval.adk_eval --eval-id TC-001
    python -m eval.adk_eval --match-type EXACT --no-llm-judge --verbose
    python -m eval.adk_eval --evalset eval/evalset.test.json \\
                            --config  eval/test_config.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Bootstrap: project root on sys.path + env
# ---------------------------------------------------------------------------
_PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(_PROJECT_ROOT))

from dotenv import load_dotenv

load_dotenv()

os.environ["PHOENIX_ENABLED"] = "false"

if not os.getenv("OPENAI_API_KEY"):
    print("❌  OPENAI_API_KEY not set. Check your .env file.")
    sys.exit(1)

from agents import set_tracing_disabled

set_tracing_disabled(True)

from backend.db.seed import seed_all
from eval.adk_criteria import MatchType, evaluate_case
from eval.case_runner import execute_test_case_runtime

# Bypass guardrails during eval so agent responses are not blocked.
# The guardrail SDK wrappers call guardrails_service underneath;
# patching it here disables both input and output guardrails globally
# for this process without touching production code.
from backend.services.guardrails import GuardrailResult, guardrails_service

guardrails_service.check_input = lambda text: GuardrailResult(
    stage="input", action="allow", reason="eval_bypass", content=text or ""
)
guardrails_service.check_output = lambda text: GuardrailResult(
    stage="output", action="allow", reason="eval_bypass", content=text or ""
)

# ---------------------------------------------------------------------------
# Default paths
# ---------------------------------------------------------------------------
_EVAL_DIR = Path(__file__).parent
_DEFAULT_EVALSET = _EVAL_DIR / "evalset.test.json"
_DEFAULT_CONFIG = _EVAL_DIR / "test_config.json"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _load_json(path: Path) -> Any:
    with open(path) as fh:
        return json.load(fh)


def _adk_case_to_runner_input(eval_case: dict) -> dict:
    """Convert an ADK eval_case to the dict shape expected by case_runner."""
    session_input = eval_case.get("session_input", {})
    return {
        "test_id": eval_case["eval_id"],
        "name": eval_case.get("name", eval_case["eval_id"]),
        "user_id": session_input.get("user_id"),
        "user_email": session_input.get("user_email"),
        "conversation": [
            {"role": "user", "content": turn["user_content"]}
            for turn in eval_case.get("conversation", [])
            if "user_content" in turn
        ],
    }


def _fmt_score(score: float | None) -> str:
    if score is None:
        return " skip"
    return f"{score:.3f}"


def _fmt_pass(passed: bool | None) -> str:
    if passed is None:
        return "  —  "
    return "  ✅ " if passed else "  ❌ "


# ---------------------------------------------------------------------------
# Core: run a single eval case
# ---------------------------------------------------------------------------

async def run_adk_eval_case(
    eval_case: dict,
    criteria_config: dict,
    match_type: MatchType,
    run_llm_judge: bool,
    verbose: bool,
) -> dict[str, Any]:
    eval_id = eval_case["eval_id"]
    name = eval_case.get("name", eval_id)
    print(f"\n{'─' * 66}")
    print(f"Eval: {eval_id} — {name}")

    runner_input = _adk_case_to_runner_input(eval_case)

    try:
        runtime_result = await execute_test_case_runtime(runner_input)
    except Exception as exc:
        print(f"  ⚠️  Runtime error: {exc}")
        return {
            "eval_id": eval_id,
            "name": name,
            "status": "ERROR",
            "error": str(exc),
            "scores": {},
            "criterion_pass": {},
            "overall_pass": False,
        }

    # Score criteria
    criteria_result = evaluate_case(
        eval_case=eval_case,
        runtime_result=runtime_result,
        criteria_config=criteria_config,
        match_type=match_type,
        run_llm_judge=run_llm_judge,
    )

    scores = criteria_result["scores"]
    criterion_pass = criteria_result["criterion_pass"]
    overall_pass = criteria_result["overall_pass"]
    reasoning = criteria_result.get("reasoning", {})

    status = "PASS" if overall_pass else "FAIL"
    status_icon = "✅ PASS" if overall_pass else "❌ FAIL"

    # Per-criterion output
    criterion_labels = {
        "tool_trajectory_avg_score": "Tool Trajectory",
        "response_match_score":      "Response Match ",
        "final_response_match_v2":   "LLM Judge      ",
    }
    for criterion, label in criterion_labels.items():
        if criterion not in scores:
            continue
        score = scores[criterion]
        passed = criterion_pass.get(criterion, True)
        threshold = criteria_result["thresholds"].get(criterion, 0)
        note = ""
        if score is None:
            note = "(skipped)"
        elif criterion in reasoning and reasoning[criterion] not in ("", "skipped"):
            note = f"— {reasoning[criterion][:60]}"
        print(
            f"  {label}: {_fmt_score(score)}  (threshold {threshold:.2f})"
            f"{_fmt_pass(None if score is None else passed)}  {note}"
        )

    if verbose:
        tools = runtime_result.get("tools_called", [])
        agents = runtime_result.get("agents_used", [])
        preview = (runtime_result.get("response_text") or "")[:200]
        print(f"  Agents: {' → '.join(agents) or '(none)'}")
        print(f"  Tools:  {tools}")
        print(f"  Response preview: {preview!r}")

    print(f"  Status: {status_icon}")

    return {
        "eval_id": eval_id,
        "name": name,
        "status": status,
        "overall_pass": overall_pass,
        "scores": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in scores.items()},
        "thresholds": criteria_result["thresholds"],
        "criterion_pass": criterion_pass,
        "reasoning": reasoning,
        "tools_called": runtime_result.get("tools_called", []),
        "agents_used": runtime_result.get("agents_used", []),
        "response_preview": (runtime_result.get("response_text") or "")[:400],
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

async def main() -> None:
    parser = argparse.ArgumentParser(
        description="ADK-style evaluation runner for the IT Support Agent",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--evalset",
        default=str(_DEFAULT_EVALSET),
        help="Path to the .test.json evalset file (default: eval/evalset.test.json)",
    )
    parser.add_argument(
        "--config",
        default=str(_DEFAULT_CONFIG),
        help="Path to test_config.json with criteria thresholds (default: eval/test_config.json)",
    )
    parser.add_argument(
        "--eval-id",
        help="Run only the eval case with this ID (e.g. TC-001)",
    )
    parser.add_argument(
        "--match-type",
        choices=["EXACT", "IN_ORDER", "ANY_ORDER"],
        default=None,
        help="Tool trajectory match strategy. Overrides test_config.json if set.",
    )
    parser.add_argument(
        "--no-llm-judge",
        action="store_true",
        help="Skip the LLM-as-judge criterion (final_response_match_v2)",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Print agent/tool details for every case",
    )
    args = parser.parse_args()

    evalset_path = Path(args.evalset)
    config_path = Path(args.config)

    if not evalset_path.exists():
        print(f"❌  Evalset not found: {evalset_path}")
        sys.exit(1)
    if not config_path.exists():
        print(f"❌  Config not found: {config_path}")
        sys.exit(1)

    evalset = _load_json(evalset_path)
    config = _load_json(config_path)

    criteria_config: dict[str, float] = config.get("criteria", {})
    match_type: MatchType = (
        args.match_type
        or config.get("tool_trajectory_match_type", "ANY_ORDER")
    )
    run_llm_judge = not args.no_llm_judge

    eval_cases: list[dict] = evalset.get("eval_cases", [])
    if args.eval_id:
        eval_cases = [c for c in eval_cases if c["eval_id"] == args.eval_id]
        if not eval_cases:
            print(f"❌  Eval ID '{args.eval_id}' not found in evalset")
            sys.exit(1)

    # --- Header ---
    print("🌱  Seeding database …")
    seed_all()

    print()
    print("╔══════════════════════════════════════════════════════════════════╗")
    print("║             ADK-Style IT Support Agent Evaluation               ║")
    print("╠══════════════════════════════════════════════════════════════════╣")
    print(f"║  Evalset   : {evalset.get('name', evalset_path.name):<52} ║")
    print(f"║  Cases     : {len(eval_cases):<52} ║")
    print(f"║  Model     : {os.getenv('OPENAI_MODEL', 'gpt-4o'):<52} ║")
    print(f"║  Match type: {match_type:<52} ║")
    print(f"║  LLM judge : {'enabled' if run_llm_judge else 'disabled':<52} ║")
    print(f"║  Time      : {datetime.now().strftime('%Y-%m-%d %H:%M:%S'):<52} ║")
    print("╠══════════════════════════════════════════════════════════════════╣")
    print("║  Criteria thresholds:                                            ║")
    for criterion, threshold in criteria_config.items():
        print(f"║    {criterion:<36}: {threshold:<27.2f} ║")
    print("╚══════════════════════════════════════════════════════════════════╝")

    # --- Run eval cases ---
    results: list[dict] = []
    for eval_case in eval_cases:
        result = await run_adk_eval_case(
            eval_case=eval_case,
            criteria_config=criteria_config,
            match_type=match_type,
            run_llm_judge=run_llm_judge,
            verbose=args.verbose,
        )
        results.append(result)

    # --- Summary ---
    n_pass = sum(1 for r in results if r["status"] == "PASS")
    n_fail = sum(1 for r in results if r["status"] == "FAIL")
    n_err = sum(1 for r in results if r["status"] == "ERROR")
    total = len(results)

    # Per-criterion aggregate scores
    crit_names = list(criteria_config.keys())
    crit_avg: dict[str, float | None] = {}
    for c in crit_names:
        valid = [
            r["scores"][c]
            for r in results
            if isinstance(r.get("scores", {}).get(c), float)
        ]
        crit_avg[c] = (sum(valid) / len(valid)) if valid else None

    print(f"\n{'═' * 66}")
    print("  EVAL RUN SUMMARY")
    print(f"{'═' * 66}")
    print(f"  Evalset ID : {evalset.get('eval_set_id', 'n/a')}")
    print(f"  Total      : {total}")
    print(f"  ✅ Pass    : {n_pass}")
    print(f"  ❌ Fail    : {n_fail}")
    print(f"  ⚠️  Error   : {n_err}")
    pass_pct = int(100 * n_pass / total) if total else 0
    print(f"  Pass rate  : {n_pass}/{total}  ({pass_pct}%)")
    print()
    print("  Average criterion scores:")
    crit_label = {
        "tool_trajectory_avg_score": "Tool Trajectory   ",
        "response_match_score":      "Response Match    ",
        "final_response_match_v2":   "LLM Judge         ",
    }
    for c in crit_names:
        avg = crit_avg.get(c)
        label = crit_label.get(c, c)
        threshold = criteria_config.get(c, 0)
        if avg is None:
            print(f"    {label}: (skipped)")
        else:
            flag = "✅" if avg >= threshold else "❌"
            print(f"    {label}: {avg:.3f}  (threshold {threshold:.2f}) {flag}")

    if n_fail > 0:
        print()
        print("  Failed cases:")
        for r in results:
            if r["status"] == "FAIL":
                failing = [k for k, v in r.get("criterion_pass", {}).items() if not v]
                score_strs = [
                    f"{k}={r['scores'].get(k, '?'):.3f}"
                    for k in failing
                    if isinstance(r["scores"].get(k), float)
                ]
                print(f"    ❌ {r['eval_id']:8} {r['name']}")
                print(f"       Failing: {', '.join(failing)}")
                if score_strs:
                    print(f"       Scores:  {', '.join(score_strs)}")

    if n_err > 0:
        print()
        print("  Errors:")
        for r in results:
            if r["status"] == "ERROR":
                print(f"    ⚠️  {r['eval_id']:8} {r.get('error')}")

    print(f"{'═' * 66}")

    # --- Save results ---
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    results_path = _EVAL_DIR / f"adk_eval_results_{timestamp}.json"
    output = {
        "eval_set_id": evalset.get("eval_set_id"),
        "name": evalset.get("name"),
        "run_timestamp": datetime.now().isoformat(),
        "model": os.getenv("OPENAI_MODEL", "gpt-4o"),
        "match_type": match_type,
        "llm_judge": run_llm_judge,
        "criteria_config": criteria_config,
        "summary": {
            "total": total,
            "passed": n_pass,
            "failed": n_fail,
            "errors": n_err,
            "pass_rate": round(n_pass / total, 3) if total else 0.0,
            "avg_scores": {
                k: round(v, 4) if v is not None else None
                for k, v in crit_avg.items()
            },
        },
        "results": results,
    }
    results_path.write_text(json.dumps(output, indent=2, ensure_ascii=False))
    print(f"\n📄  Results saved to: {results_path}")

    sys.exit(0 if n_fail == 0 and n_err == 0 else 1)


if __name__ == "__main__":
    asyncio.run(main())
