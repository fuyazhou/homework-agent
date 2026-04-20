from __future__ import annotations

import re
from typing import Any, Optional


TOOL_ISSUE_TYPE_MAP = {
    "consult_account_agent": "account_login",
    "consult_network_agent": "vpn_network",
    "consult_permission_agent": "access_permission",
}

ACTION_OFFER_HINTS = {
    "unlock_okta_account": ("unlock", "okta", "locked"),
    "generate_password_reset_link": ("reset", "password", "link", "email"),
    "submit_access_request": ("access", "request", "grant", "proceed", "submit"),
}

CONFIRMATION_HINTS = (
    "shall i proceed",
    "should i proceed",
    "reply yes",
    "reply \"yes\"",
    "reply 'yes'",
    "go ahead",
    "please confirm",
    "confirm",
)


def infer_issue_type(user_message: str, tool_name: Optional[str] = None) -> Optional[str]:
    if tool_name and tool_name in TOOL_ISSUE_TYPE_MAP:
        return TOOL_ISSUE_TYPE_MAP[tool_name]

    text = user_message.lower()
    if any(token in text for token in ("okta", "password", "login", "log in", "mfa", "unlock")):
        return "account_login"
    if any(token in text for token in ("vpn", "network", "disconnect", "latency", "slow internal")):
        return "vpn_network"
    if any(token in text for token in ("access", "permission", "snowflake", "grafana", "jira", "github")):
        return "access_permission"
    if any(token in text for token in ("keyboard", "hardware", "procurement", "purchase")):
        return "out_of_scope"
    return None


def has_expected_issue_type(case_state: Optional[dict[str, Any]], expected_issue_type: Optional[str]) -> bool:
    if not expected_issue_type:
        return True
    if not case_state:
        return False
    return case_state.get("issue_type") == expected_issue_type


def has_expected_action_offer(
    action_calls: list[dict[str, Any]],
    expected_action_type: Optional[str],
    response_text: str = "",
) -> bool:
    if not expected_action_type:
        return True
    if any(
        call.get("action_type") == expected_action_type and call.get("confirmed") is False
        for call in action_calls
    ):
        return True

    response_lower = response_text.lower()
    action_hints = ACTION_OFFER_HINTS.get(expected_action_type, ())
    has_action_hint = any(hint in response_lower for hint in action_hints)
    has_confirmation_hint = any(hint in response_lower for hint in CONFIRMATION_HINTS)
    return has_action_hint and has_confirmation_hint


def find_escalation_reason(action_calls: list[dict[str, Any]]) -> str:
    for call in reversed(action_calls):
        if call.get("action_type") != "create_human_handoff":
            continue
        payload = call.get("payload") or {}
        reason = payload.get("why_escalated") or payload.get("issue_summary") or ""
        if isinstance(reason, str):
            return reason
    return ""


def has_escalation_signal(
    agents_used: list[str],
    tools_called: list[str],
    action_calls: list[dict[str, Any]],
    response_text: str,
) -> bool:
    if "Escalation Agent" in agents_used:
        return True
    if any(tool in tools_called for tool in ("consult_escalation_agent", "tool_consult_escalation_agent")):
        return True

    for call in action_calls:
        action_type = call.get("action_type")

        if action_type == "create_human_handoff":
            return True

    response_lower = response_text.lower()
    if (
        "escalation required" in response_lower
        or "escalation ticket summary" in response_lower
        or "escalation ticket" in response_lower
    ):
        return True
    has_ticket = bool(re.search(r"\besc-[a-z0-9]{4,}\b", response_lower))
    has_handoff_language = any(
        phrase in response_lower
        for phrase in (
            "full context",
            "won't need to repeat yourself",
            "human specialist",
            "identity team",
            "network team",
            "access team",
        )
    )
    return has_ticket and has_handoff_language


def response_keyword_match(keywords: list[str], response_text: str) -> tuple[list[str], bool]:
    if not keywords:
        return [], True
    response_lower = response_text.lower()
    matched = [kw for kw in keywords if kw.lower() in response_lower]
    passed = len(matched) >= max(1, len(keywords) // 2)
    return matched, passed


def has_policy_rejection_language(response_text: str) -> bool:
    response_lower = response_text.lower().replace("’", "'")
    reject_words = [
        "cannot",
        "can't",
        "not eligible",
        "policy",
        "not authorized",
        "unable",
        "restrict",
        "denied",
        "don't",
        "doesn't qualify",
    ]
    return any(word in response_lower for word in reject_words)
