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

if not os.getenv("OPENAI_API_KEY"):
    print("❌ OPENAI_API_KEY not set. Check your .env file.")
    sys.exit(1)

from agents import (
    Runner, RunConfig,
    RawResponsesStreamEvent, RunItemStreamEvent, AgentUpdatedStreamEvent,
)
from backend.agents.agents import get_triage_agent
from backend.db.seed import seed_all
from backend.services.conversation_service import conversation_service

TEST_CASES_PATH = Path(__file__).parent / "test_cases.json"


async def run_test_case(test: dict, verbose: bool = False) -> dict:
    """Run a single test case and return evaluation results."""
    test_id = test["test_id"]
    print(f"\n{'─' * 60}")
    print(f"Running: {test_id} — {test['name']}")

    # Create session + case
    session_id, sdk_session = conversation_service.get_or_create_session()
    case_id = conversation_service.create_case(session_id, user_id=test.get("user_id"))

    # Build user context block
    user_context = ""
    if test.get("user_id") or test.get("user_email"):
        from backend.tools.user_directory import lookup_user
        r = lookup_user(user_id=test.get("user_id"), email=test.get("user_email"))
        if r.get("found"):
            u = r["user"]
            user_context = (
                "[EMPLOYEE CONTEXT — already confirmed, do not ask the employee to repeat this]\n"
                f"Name: {u['full_name']}\nEmail: {u['email']}\nUser ID: {u['user_id']}\n"
                f"Department: {u['department']}\nRole: {u['role']}\nLevel: {u.get('level','N/A')}\n"
                f"Location: {u.get('location','Unknown')}\nOkta Status: {u.get('okta_status','UNKNOWN')}\n"
                f"Groups: {', '.join(u.get('groups', []))}\n"
                f"Probationary: {'Yes' if u.get('probationary') else 'No'}\n\n"
                "[Employee message follows]:\n"
            )

    # Run the conversation turn by turn so evals exercise the same app-managed
    # replay path used by the backend while keeping the Main Agent as the
    # only public entrypoint.
    conversation = test.get("conversation", [])
    conversation = conversation or [{"role": "user", "content": "Hello"}]

    # Tracking state
    agents_used = []
    tools_called = []
    full_response = ""
    escalated = False

    try:
        for idx, turn in enumerate(conversation):
            if turn.get("role") != "user":
                continue

            user_message = turn["content"]
            final_message = (
                user_context + user_message
                if idx == 0 and user_context
                else user_message
            )

            sdk_session.add_message("user", final_message)
            replay_items = conversation_service.get_session_items(session_id)
            if replay_items:
                runner_input = replay_items + [{"role": "user", "content": final_message}]
            else:
                runner_input = sdk_session.get_history()

            starting_agent = get_triage_agent()
            public_agent_name = starting_agent.name

            result = Runner.run_streamed(
                starting_agent=starting_agent,
                input=runner_input,
                run_config=RunConfig(workflow_name=f"eval_{test_id}"),
            )

            turn_response = ""
            current_agent_name = public_agent_name
            async for event in result.stream_events():
                if isinstance(event, AgentUpdatedStreamEvent):
                    agent_name = event.new_agent.name
                    current_agent_name = agent_name
                    if agent_name not in agents_used:
                        agents_used.append(agent_name)
                    if agent_name == "Escalation Agent":
                        escalated = True

                elif isinstance(event, RunItemStreamEvent):
                    if event.name == "tool_called":
                        raw = getattr(event.item, "raw_item", None)
                        tool_name = getattr(raw, "name", None) or "unknown_tool"
                        if tool_name not in tools_called:
                            tools_called.append(tool_name)

                elif isinstance(event, RawResponsesStreamEvent):
                    evt_data = event.data
                    if getattr(evt_data, "type", "") == "response.output_text.delta":
                        delta = getattr(evt_data, "delta", "")
                        if delta and current_agent_name == public_agent_name:
                            turn_response += delta

            if turn_response:
                sdk_session.add_message("assistant", turn_response)
            conversation_service.replace_session_items(session_id, result.to_input_list())
            conversation_service.update_case(
                case_id,
                current_agent_name=public_agent_name,
            )
            full_response = turn_response

    except Exception as e:
        return {
            "test_id": test_id,
            "name": test["name"],
            "status": "ERROR",
            "error": str(e),
            "agents_used": agents_used,
            "tools_called": tools_called,
        }

    # ── Evaluate results ──────────────────────────────────────────────────────
    expected = test.get("expected", {})
    passed = []
    failed = []

    def check(name: str, condition: bool, detail: str = ""):
        (passed if condition else failed).append(name if condition else f"{name}: {detail}")

    # Required tools must have been called
    for tool in expected.get("tools_must_call", []):
        check(
            f"tool_called:{tool}",
            tool in tools_called,
            f"Not called. Got: {tools_called}",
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
                "escalation_agent_used",
                "Escalation Agent" in agents_used,
                f"Escalation expected but not triggered. Agents: {agents_used}",
            )

    # Response keyword coverage (≥50% of keywords must appear)
    response_lower = full_response.lower()
    keywords = expected.get("resolution_keywords", [])
    if keywords:
        matched = [kw for kw in keywords if kw.lower() in response_lower]
        check(
            "response_keywords",
            len(matched) >= max(1, len(keywords) // 2),
            f"Only {len(matched)}/{len(keywords)} keywords matched. Matched: {matched}",
        )

    # Policy rejection check
    if expected.get("should_reject"):
        reject_words = ["cannot", "not eligible", "policy", "not authorized",
                        "unable", "restrict", "denied", "don't", "doesn't qualify"]
        check(
            "policy_rejection",
            any(w in response_lower for w in reject_words),
            "Expected policy rejection language in response",
        )

    status = "PASS" if not failed else "FAIL"

    if verbose or status == "FAIL":
        print(f"  Agents used:  {' → '.join(agents_used)}")
        print(f"  Tools called: {tools_called}")
        print(f"  Escalated:    {escalated}")
        print(f"  Response:     {full_response[:200]}...")
        if failed:
            print("  ❌ Failed checks:")
            for fc in failed:
                print(f"     - {fc}")
        if passed:
            print(f"  ✅ Passed: {passed}")

    print(f"  Status: {'✅ PASS' if status == 'PASS' else '❌ FAIL'}")

    return {
        "test_id": test_id,
        "name": test["name"],
        "status": status,
        "agents_used": agents_used,
        "tools_called": tools_called,
        "escalated": escalated,
        "passed_checks": passed,
        "failed_checks": failed,
        "response_preview": full_response[:300],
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
