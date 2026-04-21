"""
OpenAI Agents SDK–compatible guardrail functions for the IT support agent.

These wrap GuardrailsService into the SDK's InputGuardrail / OutputGuardrail
protocol so they can be attached directly to Agent instances.

Input guardrail  → rejects off-topic, prompt-injection, and flagged messages
                   before the agent wastes tokens on them.
Output guardrail → blocks or redacts agent responses that contain sensitive
                   internal material or fail the moderation check.
"""
from __future__ import annotations

import logging
from typing import Any

from agents import Agent, GuardrailFunctionOutput, RunContextWrapper
from agents import input_guardrail, output_guardrail

from backend.services.guardrails import (
    GuardrailResult,
    extract_last_user_text as _extract_last_user_text,
    extract_output_text as _extract_output_text,
    guardrails_service,
)

logger = logging.getLogger(__name__)


# ── input guardrail ───────────────────────────────────────────────────────────

@input_guardrail(name="it_input_policy", run_in_parallel=False)
def it_input_guardrail(
    ctx: RunContextWrapper[Any],
    agent: Agent[Any],
    input_data: Any,
) -> GuardrailFunctionOutput:
    """
    Validate user input before the agent processes it.

    Blocks empty messages, inputs that are too long, prompt-injection attempts,
    out-of-scope requests, and content that fails OpenAI moderation.
    """
    text = _extract_last_user_text(input_data)
    result: GuardrailResult = guardrails_service.check_input(text)

    triggered = result.action == "block"
    if triggered:
        logger.warning(
            "[guardrail:input] BLOCKED — reason=%s | text_preview=%.80r",
            result.reason,
            text,
        )
    else:
        logger.debug("[guardrail:input] ALLOWED — reason=%s", result.reason)

    return GuardrailFunctionOutput(
        output_info=result,
        tripwire_triggered=triggered,
    )


# ── output guardrail ──────────────────────────────────────────────────────────

@output_guardrail(name="it_output_policy")
def it_output_guardrail(
    ctx: RunContextWrapper[Any],
    agent: Agent[Any],
    agent_output: Any,
) -> GuardrailFunctionOutput:
    """
    Validate agent output before it reaches the user.

    Blocks responses that expose internal system details, credentials, or
    chain-of-thought, and redacts content that passes a softer sensitivity check.
    """
    text = _extract_output_text(agent_output)
    result: GuardrailResult = guardrails_service.check_output(text)

    triggered = result.action == "block"
    if triggered:
        logger.warning(
            "[guardrail:output] BLOCKED — reason=%s | preview=%.80r",
            result.reason,
            text,
        )
    elif result.action == "redact":
        logger.info("[guardrail:output] REDACTED — reason=%s", result.reason)
    else:
        logger.debug("[guardrail:output] ALLOWED — reason=%s", result.reason)

    return GuardrailFunctionOutput(
        output_info=result,
        tripwire_triggered=triggered,
    )
