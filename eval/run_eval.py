"""
Evaluation runner for IT Support Agent.
Runs labeled test cases and checks agent behavior.

Usage:
    python -m eval.run_eval
    python -m eval.run_eval --test-id TC-001
    python -m eval.run_eval --verbose
"""

import asyncio
import json
import os
import sys
import argparse
from datetime import datetime
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()

os.environ["PHOENIX_ENABLED"] = "false"

if not os.getenv("OPENAI_API_KEY"):
    print("❌ OPENAI_API_KEY not set. Check your .env file.")
    sys.exit(1)

from backend.db.seed import seed_all
from eval.case_runner import execute_test_case_runtime
from eval.eval_checks import (
    find_escalation_reason,
    has_escalation_signal,
    has_expected_action_offer,
    has_expected_issue_type,
    has_policy_rejection_language,
    response_keyword_match,
)

from agents import set_tracing_disabled

set_tracing_disabled(True)

TEST_CASES_PATH = Path(__file__).parent / "test_cases.json"

async def run_test_case(test: dict, verbose: bool = False) -> dict:
    test_id = test["test_id"]
    print(f"\n{'─' * 60}")
    print(f"Running: {test_id} — {test['name']}")

    try:
        runtime_result = await execute_test_case_runtime(test)
    except Exception as e:
        return {
            "test_id": test_id,
            "name": test["name"],
            "status": "ERROR",
            "error": str(e),
            "agents_used": [],
            "tools_called": [],
        }

    agents_used = runtime_result["agents_used"]
    tools_called = runtime_result["tools_called"]
    turn_responses = runtime_result["turn_responses"]
    case_state = runtime_result["case_state"]
    observed_issue_type = runtime_result["issue_type"]
    response_text = runtime_result["response_text"]
    action_calls = runtime_result["action_calls"]

    # ── Evaluate results ──────────────────────────────────────────────────────
    expected = test.get("expected", {})
    passed = []
    failed = []
    skipped = []

    def check(name: str, condition: bool, detail: str = ""):
        (passed if condition else failed).append(name if condition else f"{name}: {detail}")

    # Required tools must have been called
    for tool in expected.get("tools_must_call", []):
        check(
            f"tool_called:{tool}",
            tool in tools_called,
            f"Not called. Got: {tools_called}",
        )

    expected_issue_type = expected.get("issue_type")
    if expected_issue_type:
        check(
            "issue_type",
            has_expected_issue_type(case_state, expected_issue_type),
            f"Expected issue_type={expected_issue_type}, got {case_state.get('issue_type') if case_state else observed_issue_type}",
        )

    escalated = has_escalation_signal(
        agents_used=agents_used,
        tools_called=tools_called,
        action_calls=action_calls,
        response_text=response_text,
    )

    # Escalation decision
    expected_escalate = expected.get("should_escalate")
    if expected_escalate is not None:
        check(
            "escalation_decision",
            escalated == expected_escalate,
            f"Expected escalated={expected_escalate}, got {escalated}",
        )
        if expected_escalate:
            check(
                "escalation_artifact",
                escalated,
                f"Escalation expected but not triggered. Agents: {agents_used}, tools: {tools_called}, action_calls: {action_calls}",
            )
            if expected.get("escalation_reason_contains"):
                escalation_reason = find_escalation_reason(action_calls)
                expected_reason = expected["escalation_reason_contains"].lower()
                check(
                    "escalation_reason",
                    expected_reason in escalation_reason.lower()
                    or expected_reason in " ".join(turn_responses).lower(),
                    f"Expected escalation reason containing '{expected_reason}', got '{escalation_reason}'",
                )

    expected_action_offer = expected.get("should_offer_action")
    if expected_action_offer:
        check(
            "action_offer",
            has_expected_action_offer(action_calls, expected_action_offer, response_text=response_text),
            f"Expected confirmed=False offer for '{expected_action_offer}', got {action_calls}",
        )
    keywords = expected.get("resolution_keywords", [])
    if keywords:
        matched, keywords_passed = response_keyword_match(keywords, response_text)
        check(
            "response_keywords",
            keywords_passed,
            f"Only {len(matched)}/{len(keywords)} keywords matched. Matched: {matched}",
        )

    # Policy rejection check
    if expected.get("should_reject"):
        check(
            "policy_rejection",
            has_policy_rejection_language(response_text),
            "Expected policy rejection language in response",
        )

    if expected.get("subtype"):
        skipped.append("subtype: unsupported in current runtime state")

    status = "PASS" if not failed else "FAIL"
    score = len(passed) / (len(passed) + len(failed)) if (len(passed) + len(failed)) else 1.0

    if verbose or status == "FAIL":
        print(f"  Agents used:  {' → '.join(agents_used)}")
        print(f"  Tools called: {tools_called}")
        print(f"  Action calls: {json.dumps(action_calls, ensure_ascii=False)}")
        print(f"  Escalated:    {escalated}")
        print(f"  Case issue:   {case_state.get('issue_type') if case_state else observed_issue_type}")
        print(f"  Response:     {response_text[:200]}...")
        if failed:
            print("  ❌ Failed checks:")
            for fc in failed:
                print(f"     - {fc}")
        if passed:
            print(f"  ✅ Passed: {passed}")
        if skipped:
            print(f"  ⏭️  Skipped: {skipped}")

    print(f"  Status: {'✅ PASS' if status == 'PASS' else '❌ FAIL'}")

    return {
        "test_id": test_id,
        "name": test["name"],
        "status": status,
        "agents_used": agents_used,
        "tools_called": tools_called,
        "action_calls": list(action_calls),
        "escalated": escalated,
        "passed_checks": passed,
        "failed_checks": failed,
        "skipped_checks": skipped,
        "score": round(score, 3),
        "response_preview": response_text[:300],
    }


async def main():
    parser = argparse.ArgumentParser(description="IT Support Agent Evaluator")
    parser.add_argument("--test-id", help="Run only a specific test ID (e.g. TC-001)")
    parser.add_argument("--verbose", "-v", action="store_true")
    args = parser.parse_args()

    print("🌱 Seeding database...")
    seed_all()

    print("\n🧪 IT Support Agent Evaluation")
    print(f"    Model: {os.getenv('OPENAI_MODEL', 'gpt-4o')}")
    print(f"    Time:  {datetime.now().isoformat()}")

    test_cases = json.loads(TEST_CASES_PATH.read_text())

    if args.test_id:
        test_cases = [t for t in test_cases if t["test_id"] == args.test_id]
        if not test_cases:
            print(f"❌ Test ID '{args.test_id}' not found")
            sys.exit(1)

    results = []
    for test in test_cases:
        result = await run_test_case(test, verbose=args.verbose)
        results.append(result)

    # ── Summary ───────────────────────────────────────────────────────────────
    n_pass = sum(1 for r in results if r["status"] == "PASS")
    n_fail = sum(1 for r in results if r["status"] == "FAIL")
    n_err  = sum(1 for r in results if r["status"] == "ERROR")
    total  = len(results)

    print(f"\n{'═' * 60}")
    print("EVALUATION SUMMARY")
    print(f"{'═' * 60}")
    print(f"  Total:   {total}")
    print(f"  ✅ Pass:  {n_pass}")
    print(f"  ❌ Fail:  {n_fail}")
    print(f"  ⚠️  Error: {n_err}")
    print(f"  Score:   {n_pass}/{total} ({100 * n_pass // total if total else 0}%)")
    print(f"{'═' * 60}")

    for r in results:
        if r["status"] == "FAIL":
            print(f"\n  ❌ {r['test_id']}: {r['name']}")
            for fc in r.get("failed_checks", []):
                print(f"      - {fc}")

    for r in results:
        if r["status"] == "ERROR":
            print(f"\n  ⚠️  {r['test_id']}: {r.get('error')}")

    # Save results
    results_path = Path(__file__).parent / f"eval_results_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    results_path.write_text(json.dumps(results, indent=2))
    print(f"\n📄 Results saved to: {results_path}")

    sys.exit(0 if n_fail == 0 and n_err == 0 else 1)


if __name__ == "__main__":
    asyncio.run(main())
