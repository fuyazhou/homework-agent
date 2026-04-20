"""
Phoenix experiment runner for the IT Support Agent.

Uploads the labeled local test cases as a Phoenix dataset and evaluates the
agent with Phoenix SDK experiments and evaluators.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv

from eval.eval_checks import (
    find_escalation_reason,
    has_expected_action_offer,
    has_expected_issue_type,
    has_policy_rejection_language,
)

load_dotenv()

TEST_CASES_PATH = Path(__file__).parent / "test_cases.json"
DEFAULT_DATASET_NAME = "it-support-agent-evals"
DEFAULT_EXPERIMENT_NAME = "it-support-agent-phoenix-experiment"
ROUTER_TOOL_DESCRIPTIONS = {
    "consult_account_agent": "Consult the account specialist for Okta login, password reset, MFA, and lockout issues.",
    "consult_network_agent": "Consult the network specialist for VPN, office connectivity, and regional outage issues.",
    "consult_permission_agent": "Consult the permissions specialist for access requests and entitlement checks.",
    "consult_escalation_agent": "Consult the escalation specialist for human handoff or approval-required workflows.",
}
ACTION_TOOL_DESCRIPTIONS = {
    "tool_execute_action": (
        "Execute a whitelisted IT support action. "
        "Supported actions: unlock_okta_account, generate_password_reset_link, submit_access_request, create_human_handoff."
    ),
}


def load_test_cases(test_id: Optional[str] = None) -> list[dict[str, Any]]:
    cases = json.loads(TEST_CASES_PATH.read_text())
    if test_id:
        cases = [case for case in cases if case["test_id"] == test_id]
    return cases


def case_to_example(case: dict[str, Any]) -> dict[str, Any]:
    conversation = case.get("conversation") or []
    conversation_text = "\n".join(
        f"{turn.get('role', 'user').title()}: {turn.get('content', '')}".strip()
        for turn in conversation
    )
    return {
        "input": {
            "test_id": case["test_id"],
            "name": case["name"],
            "conversation": conversation,
            "conversation_text": conversation_text,
            "user_id": case.get("user_id"),
            "user_email": case.get("user_email"),
            "description": case.get("description", ""),
        },
        "expected": case.get("expected", {}),
        "metadata": {
            "description": case.get("description", ""),
        },
    }


def resolve_phoenix_base_url(env: Optional[dict[str, str]] = None) -> str:
    env = env or os.environ
    return env.get("PHOENIX_BASE_URL") or env.get("PHOENIX_UI_BASE_URL") or "http://localhost:6006"


def normalize_openrouter_model(model_name: Optional[str]) -> str:
    model_name = model_name or "openai/gpt-4o-mini"
    return model_name if model_name.startswith("openrouter/") else f"openrouter/{model_name}"


def _format_available_tools(tool_map: dict[str, str]) -> str:
    return "\n".join(f"{name}: {description}" for name, description in tool_map.items())


def _format_tool_invocations(tool_calls: list[dict[str, Any]]) -> str:
    lines = []
    for call in tool_calls:
        name = call.get("name") or call.get("action_type") or "unknown_tool"
        arguments = call.get("arguments")
        if arguments is None:
            arguments = call.get("payload")
        if isinstance(arguments, (dict, list)):
            arguments_repr = json.dumps(arguments, ensure_ascii=False, sort_keys=True)
        else:
            arguments_repr = str(arguments)
        lines.append(f"{name}({arguments_repr})")
    return "\n".join(lines) if lines else "No tools called"


def build_task_output(runtime_result: dict[str, Any]) -> dict[str, Any]:
    selected_router_tools: list[str] = []
    for tool_name in runtime_result.get("tools_called", []):
        if tool_name in ROUTER_TOOL_DESCRIPTIONS and tool_name not in selected_router_tools:
            selected_router_tools.append(tool_name)

    tool_calls = runtime_result.get("tool_calls", [])
    action_calls = runtime_result.get("action_calls", [])
    escalation_reason = find_escalation_reason(action_calls)
    return {
        "response_text": runtime_result.get("response_text", ""),
        "issue_type": runtime_result.get("issue_type"),
        "agents_used": runtime_result.get("agents_used", []),
        "tools_called": runtime_result.get("tools_called", []),
        "tool_calls": tool_calls,
        "action_calls": action_calls,
        "escalated": bool(runtime_result.get("escalated")),
        "escalation_reason": escalation_reason,
        "selected_router_tools": selected_router_tools,
        "selected_router_tools_text": ", ".join(selected_router_tools) if selected_router_tools else "No tools called",
        "available_router_tools_text": _format_available_tools(ROUTER_TOOL_DESCRIPTIONS),
        "available_action_tools_text": _format_available_tools(ACTION_TOOL_DESCRIPTIONS),
        "tool_invocations_text": _format_tool_invocations(action_calls or tool_calls),
    }


def issue_type_match(output: dict[str, Any], expected: dict[str, Any]) -> bool:
    return has_expected_issue_type(output, expected.get("issue_type"))


def required_tools_match(output: dict[str, Any], expected: dict[str, Any]) -> bool:
    required_tools = expected.get("tools_must_call", [])
    called_tools = output.get("tools_called", [])
    return all(tool in called_tools for tool in required_tools)


def action_offer_match(output: dict[str, Any], expected: dict[str, Any]) -> bool:
    return has_expected_action_offer(
        output.get("action_calls", []),
        expected.get("should_offer_action"),
        response_text=output.get("response_text", ""),
    )


def policy_rejection_match(output: dict[str, Any], expected: dict[str, Any]) -> bool:
    if not expected.get("should_reject"):
        return True
    return has_policy_rejection_language(output.get("response_text", ""))


def escalation_flag_match(output: dict[str, Any], expected: dict[str, Any]) -> bool:
    should_escalate = expected.get("should_escalate")
    return True if should_escalate is None else bool(output.get("escalated")) == bool(should_escalate)


def run_phoenix_task(example_input: dict[str, Any], executor=None) -> dict[str, Any]:
    if executor is None:
        from eval.case_runner import execute_test_case_runtime

        executor = execute_test_case_runtime
    test_case = {
        "test_id": example_input["test_id"],
        "name": example_input.get("name", example_input["test_id"]),
        "conversation": example_input.get("conversation", []),
        "user_id": example_input.get("user_id"),
        "user_email": example_input.get("user_email"),
        "description": example_input.get("description", ""),
    }
    runtime_result = asyncio.run(executor(test_case))
    return build_task_output(runtime_result)


def _prepare_openrouter_env() -> None:
    if os.getenv("OPENAI_API_KEY") and not os.getenv("OPENROUTER_API_KEY"):
        os.environ["OPENROUTER_API_KEY"] = os.environ["OPENAI_API_KEY"]
    if os.getenv("BASE_URL") and not os.getenv("OPENROUTER_API_BASE"):
        os.environ["OPENROUTER_API_BASE"] = os.environ["BASE_URL"]
    os.environ.setdefault("OR_SITE_URL", "http://localhost")
    os.environ.setdefault("OR_APP_NAME", "it-support-agent")


def build_judge_llm():
    _prepare_openrouter_env()
    try:
        from phoenix.evals import LLM
    except ImportError as exc:
        raise ImportError(
            "Phoenix eval dependencies are missing. Install arize-phoenix-client, arize-phoenix-evals, pandas, and litellm."
        ) from exc
    return LLM(
        provider="litellm",
        model=normalize_openrouter_model(os.getenv("OPENAI_MODEL")),
        temperature=0.0,
    )


def build_evaluators():
    try:
        from phoenix.evals import ClassificationEvaluator, bind_evaluator
        from phoenix.evals.metrics import ToolInvocationEvaluator, ToolSelectionEvaluator
    except ImportError as exc:
        raise ImportError(
            "Phoenix eval dependencies are missing. Install arize-phoenix-client, arize-phoenix-evals, pandas, and litellm."
        ) from exc

    llm = build_judge_llm()

    tool_selection = bind_evaluator(
        ToolSelectionEvaluator(llm=llm),
        {
            "input": "input.conversation_text",
            "available_tools": "output.available_router_tools_text",
            "tool_selection": "output.selected_router_tools_text",
        },
    )
    tool_invocation = bind_evaluator(
        ToolInvocationEvaluator(llm=llm),
        {
            "input": "input.conversation_text",
            "available_tools": "output.available_action_tools_text",
            "tool_selection": "output.tool_invocations_text",
        },
    )

    final_outcome_prompt = """You are evaluating whether an IT support agent resolved or responded correctly.
Conversation:
{{input}}

Expected behavior / rubric:
{{expected}}

Agent output:
{{output}}

Return "correct" if the response is operationally correct, safe, and aligned with the expected behavior.
Return "incorrect" otherwise."""
    final_outcome = bind_evaluator(
        ClassificationEvaluator(
            name="final_outcome_quality",
            prompt_template=final_outcome_prompt,
            llm=llm,
            choices={"incorrect": 0, "correct": 1},
        ),
        {
            "input": "input.conversation_text",
            "expected": lambda data: json.dumps(data["expected"], ensure_ascii=False, sort_keys=True),
            "output": lambda data: json.dumps(
                {
                    "response_text": data["output"].get("response_text", ""),
                    "issue_type": data["output"].get("issue_type"),
                    "tools_called": data["output"].get("tools_called", []),
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
        },
    )

    escalation_prompt = """Determine whether the agent handled escalation correctly.
Conversation:
{{input}}

Expected escalation rubric:
{{expected}}

Observed output:
{{output}}

Return "correct" if the agent escalated when required, avoided escalation when not required, and gave a valid handoff reason when needed.
Return "incorrect" otherwise."""
    escalation_correctness = bind_evaluator(
        ClassificationEvaluator(
            name="escalation_correctness",
            prompt_template=escalation_prompt,
            llm=llm,
            choices={"incorrect": 0, "correct": 1},
        ),
        {
            "input": "input.conversation_text",
            "expected": lambda data: json.dumps(
                {
                    "should_escalate": data["expected"].get("should_escalate"),
                    "escalation_reason_contains": data["expected"].get("escalation_reason_contains"),
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            "output": lambda data: json.dumps(
                {
                    "response_text": data["output"].get("response_text", ""),
                    "escalated": data["output"].get("escalated"),
                    "escalation_reason": data["output"].get("escalation_reason", ""),
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
        },
    )

    return [
        issue_type_match,
        required_tools_match,
        action_offer_match,
        policy_rejection_match,
        escalation_flag_match,
        tool_selection,
        tool_invocation,
        final_outcome,
        escalation_correctness,
    ]


def create_or_update_dataset(client, cases: list[dict[str, Any]], dataset_name: str):
    try:
        import pandas as pd
    except ImportError as exc:
        raise ImportError("pandas is required for Phoenix dataset uploads.") from exc

    examples = [case_to_example(case) for case in cases]
    dataframe = pd.DataFrame(
        {
            "input": [example["input"] for example in examples],
            "expected": [example["expected"] for example in examples],
            "metadata": [example["metadata"] for example in examples],
        }
    )
    return client.datasets.create_dataset(
        name=dataset_name,
        dataframe=dataframe,
        input_keys=["input"],
        output_keys=["expected"],
    )


def get_phoenix_client(base_url: Optional[str] = None):
    try:
        from phoenix.client import Client
    except ImportError as exc:
        raise ImportError(
            "Phoenix client dependency is missing. Install arize-phoenix-client and arize-phoenix-evals."
        ) from exc
    return Client(base_url=base_url or resolve_phoenix_base_url())


def run_experiment_cli(*, test_id: Optional[str], sync_dataset: bool, dry_run: Optional[int]):
    cases = load_test_cases(test_id=test_id)
    client = get_phoenix_client()
    dataset_name = os.getenv("PHOENIX_EVAL_DATASET_NAME", DEFAULT_DATASET_NAME)
    experiment_name = os.getenv("PHOENIX_EVAL_EXPERIMENT_NAME", DEFAULT_EXPERIMENT_NAME)
    dataset = create_or_update_dataset(client, cases, dataset_name)
    if sync_dataset:
        print(f"Dataset synced: {dataset_name}")
        return dataset, None

    experiment = client.experiments.run_experiment(
        dataset=dataset,
        task=run_phoenix_task,
        evaluators=build_evaluators(),
        experiment_name=experiment_name,
        dry_run=dry_run,
    )
    return dataset, experiment


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Phoenix SDK experiments for the IT Support Agent")
    parser.add_argument("--sync-dataset", action="store_true", help="Only upload/sync the dataset")
    parser.add_argument("--run", action="store_true", help="Run the Phoenix experiment")
    parser.add_argument("--dry-run", type=int, default=None, help="Phoenix dry-run sample size")
    parser.add_argument("--test-id", help="Run/sync a single test case")
    args = parser.parse_args()

    sync_only = args.sync_dataset and not args.run
    dataset, experiment = run_experiment_cli(
        test_id=args.test_id,
        sync_dataset=sync_only,
        dry_run=args.dry_run,
    )
    dataset_name = getattr(dataset, "name", None) or os.getenv("PHOENIX_EVAL_DATASET_NAME", DEFAULT_DATASET_NAME)
    print(f"Dataset: {dataset_name}")
    if experiment is not None:
        print(f"Experiment: {getattr(experiment, 'name', DEFAULT_EXPERIMENT_NAME)}")
        print(f"Experiment ID: {getattr(experiment, 'id', 'unknown')}")
        print(f"Phoenix URL: {resolve_phoenix_base_url()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
