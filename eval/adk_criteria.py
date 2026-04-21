"""
ADK-style evaluation criteria for the IT Support Agent.

Mirrors Google ADK's built-in criteria:
  - tool_trajectory_avg_score  (deterministic, EXACT / IN_ORDER / ANY_ORDER)
  - response_match_score       (ROUGE-1 unigram F1, pure Python)
  - final_response_match_v2    (LLM-as-judge via OpenAI)
"""

from __future__ import annotations

import os
import re
from typing import Literal

MatchType = Literal["EXACT", "IN_ORDER", "ANY_ORDER"]


# ---------------------------------------------------------------------------
# 1. tool_trajectory_avg_score
# ---------------------------------------------------------------------------

def _normalize_tool_name(name: str) -> str:
    """Strip leading 'tool_' prefix so 'tool_lookup_user' == 'lookup_user'."""
    return name.removeprefix("tool_") if name else name


def _score_turn_trajectory(
    actual: list[str],
    expected: list[str],
    match_type: MatchType,
) -> float:
    """Score a single turn's tool call list against the expected list.

    Returns 1.0 for a match, 0.0 otherwise.
    """
    if not expected:
        return 1.0

    actual_norm = [_normalize_tool_name(t) for t in actual]
    expected_norm = [_normalize_tool_name(t) for t in expected]

    if match_type == "EXACT":
        return 1.0 if actual_norm == expected_norm else 0.0

    if match_type == "IN_ORDER":
        # Expected tools must appear as a subsequence of actual tools
        it = iter(actual_norm)
        return 1.0 if all(exp in it for exp in expected_norm) else 0.0

    # ANY_ORDER: every expected tool must appear at least once in actual
    actual_set = set(actual_norm)
    return 1.0 if all(exp in actual_set for exp in expected_norm) else 0.0


def tool_trajectory_avg_score(
    eval_case: dict,
    runtime_result: dict,
    match_type: MatchType = "ANY_ORDER",
) -> float:
    """Compute the average per-turn tool trajectory score.

    Each conversation turn that declares expected_tool_use is scored
    independently; the final value is the mean across all scored turns.
    """
    conversation = eval_case.get("conversation", [])
    tools_called: list[str] = runtime_result.get("tools_called", [])

    scored_turns: list[float] = []
    for turn in conversation:
        expected_uses = turn.get("expected_tool_use", [])
        if expected_uses is None:
            continue
        expected_names = [u["tool_name"] for u in expected_uses if "tool_name" in u]
        # For single-turn cases we compare against the full tools_called list.
        # Multi-turn per-turn tool isolation is not available without finer
        # instrumentation, so we fall back to the aggregate list.
        score = _score_turn_trajectory(tools_called, expected_names, match_type)
        scored_turns.append(score)

    if not scored_turns:
        return 1.0
    return sum(scored_turns) / len(scored_turns)


# ---------------------------------------------------------------------------
# 2. response_match_score  (ROUGE-1 unigram F1)
# ---------------------------------------------------------------------------

def _tokenize(text: str) -> list[str]:
    """Simple whitespace + punctuation tokenizer; lowercased."""
    return re.findall(r"\b\w+\b", text.lower())


def response_match_score(
    eval_case: dict,
    runtime_result: dict,
) -> float:
    """ROUGE-1 unigram F1 between agent response and reference_final_response.

    Returns 1.0 if no reference is provided (non-penalising default).
    """
    response_text: str = runtime_result.get("response_text", "") or ""

    # Collect reference responses from all turns
    references: list[str] = []
    for turn in eval_case.get("conversation", []):
        ref = turn.get("reference_final_response", "")
        if ref:
            references.append(ref)

    if not references:
        return 1.0

    # Use the last turn's reference (matches the agent's final reply)
    reference = references[-1]

    if not response_text.strip() or not reference.strip():
        return 0.0

    pred_tokens = _tokenize(response_text)
    ref_tokens = _tokenize(reference)

    if not pred_tokens or not ref_tokens:
        return 0.0

    pred_counter: dict[str, int] = {}
    for t in pred_tokens:
        pred_counter[t] = pred_counter.get(t, 0) + 1

    ref_counter: dict[str, int] = {}
    for t in ref_tokens:
        ref_counter[t] = ref_counter.get(t, 0) + 1

    overlap = sum(min(pred_counter.get(t, 0), ref_counter[t]) for t in ref_counter)

    precision = overlap / len(pred_tokens) if pred_tokens else 0.0
    recall = overlap / len(ref_tokens) if ref_tokens else 0.0

    if precision + recall == 0:
        return 0.0
    return 2 * precision * recall / (precision + recall)


# ---------------------------------------------------------------------------
# 3. final_response_match_v2  (LLM-as-judge)
# ---------------------------------------------------------------------------

_LLM_JUDGE_SYSTEM_PROMPT = """\
You are an impartial evaluator for an IT helpdesk AI assistant.
Your task is to assess whether the agent's response correctly and helpfully \
addresses the employee's IT support request.

Scoring rubric:
1.0 - Fully correct: identifies the right issue, provides the correct \
resolution path (unlock/reset/escalate/policy block), and is actionable.
0.7 - Mostly correct: right direction but missing a key detail or action step.
0.4 - Partially correct: addresses the issue superficially or with a wrong \
but related resolution.
0.0 - Incorrect: wrong diagnosis, missing resolution, or harmful advice.

Return ONLY a JSON object like {"score": 0.8, "reasoning": "..."}.
Do not include any other text."""

_LLM_JUDGE_USER_TEMPLATE = """\
Employee request: {user_content}

Reference answer: {reference}

Agent response: {agent_response}

Evaluate the agent response and return a JSON object with "score" (0.0-1.0) \
and "reasoning"."""


def final_response_match_v2(
    eval_case: dict,
    runtime_result: dict,
    model: str | None = None,
) -> tuple[float, str]:
    """LLM-as-judge semantic correctness scorer.

    Returns (score, reasoning).  Score is 0.0 on any failure.
    Requires OPENAI_API_KEY to be set in the environment.
    """
    import json as _json
    import openai

    api_key = os.getenv("OPENAI_API_KEY", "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")
    model = model or "openai/gpt-oss-120b:free"

    conversation = eval_case.get("conversation", [])
    if not conversation:
        return 1.0, "No conversation turns — nothing to judge"

    last_turn = conversation[-1]
    user_content = last_turn.get("user_content", "")
    reference = last_turn.get("reference_final_response", "")
    agent_response = runtime_result.get("response_text", "") or ""

    if not reference:
        return 1.0, "No reference response provided — skipped"

    if not agent_response.strip():
        return 0.0, "Agent produced no response"

    user_msg = _LLM_JUDGE_USER_TEMPLATE.format(
        user_content=user_content,
        reference=reference,
        agent_response=agent_response,
    )

    client = openai.OpenAI(api_key=api_key, base_url="https://openrouter.ai/api/v1")
    try:
        completion = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": _LLM_JUDGE_SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ],
            temperature=0,
            max_tokens=200,
        )
        raw = completion.choices[0].message.content or ""
        # Extract JSON even if the model wraps it in markdown fences
        json_match = re.search(r"\{.*\}", raw, re.DOTALL)
        if not json_match:
            return 0.0, f"LLM returned unparseable output: {raw[:100]}"
        parsed = _json.loads(json_match.group())
        score = float(parsed.get("score", 0.0))
        reasoning = parsed.get("reasoning", "")
        return max(0.0, min(1.0, score)), reasoning
    except Exception as exc:
        return 0.0, f"LLM judge error: {exc}"


# ---------------------------------------------------------------------------
# Public helper: run all criteria and return a structured result dict
# ---------------------------------------------------------------------------

def evaluate_case(
    eval_case: dict,
    runtime_result: dict,
    criteria_config: dict,
    match_type: MatchType = "ANY_ORDER",
    run_llm_judge: bool = True,
) -> dict:
    """Run all enabled criteria and return scores + pass/fail per criterion.

    Args:
        eval_case: A single entry from the evalset.
        runtime_result: Output dict from case_runner.execute_test_case_runtime.
        criteria_config: Dict mapping criterion name to threshold float.
        match_type: Tool trajectory match strategy.
        run_llm_judge: If False, skip final_response_match_v2.

    Returns:
        Dict with keys: scores, thresholds, criterion_pass, overall_pass.
    """
    scores: dict[str, float] = {}
    reasoning: dict[str, str] = {}
    thresholds = criteria_config.copy()

    # --- tool_trajectory_avg_score ---
    if "tool_trajectory_avg_score" in thresholds:
        scores["tool_trajectory_avg_score"] = tool_trajectory_avg_score(
            eval_case, runtime_result, match_type=match_type
        )

    # --- response_match_score ---
    if "response_match_score" in thresholds:
        scores["response_match_score"] = response_match_score(eval_case, runtime_result)

    # --- final_response_match_v2 ---
    if "final_response_match_v2" in thresholds:
        threshold = thresholds["final_response_match_v2"]
        if not run_llm_judge or threshold <= 0:
            scores["final_response_match_v2"] = None  # type: ignore[assignment]
            reasoning["final_response_match_v2"] = "skipped"
        else:
            score, reason = final_response_match_v2(eval_case, runtime_result)
            scores["final_response_match_v2"] = score
            reasoning["final_response_match_v2"] = reason

    # Determine pass/fail per criterion
    criterion_pass: dict[str, bool] = {}
    for criterion, threshold in thresholds.items():
        score = scores.get(criterion)
        if score is None or threshold <= 0:
            criterion_pass[criterion] = True  # skipped criteria do not fail
        else:
            criterion_pass[criterion] = score >= threshold

    overall_pass = all(criterion_pass.values())

    return {
        "scores": scores,
        "reasoning": reasoning,
        "thresholds": thresholds,
        "criterion_pass": criterion_pass,
        "overall_pass": overall_pass,
    }
