"""
Policy Engine — loads and evaluates policy rules for action authorization.
"""

import json
import yaml
from pathlib import Path
from typing import Optional
from backend.db.database import get_connection


POLICY_PATH = Path(__file__).parent.parent.parent / "data" / "policy_rules.yaml"
_policy_cache: Optional[dict] = None


def _load_policy() -> dict:
    global _policy_cache
    if _policy_cache is None:
        _policy_cache = yaml.safe_load(POLICY_PATH.read_text())
    return _policy_cache


def check_action_allowed(action_type: str) -> dict:
    """
    Check if an action is allowed for the agent to execute.
    
    Returns:
        {
            "allowed": bool,
            "requires_confirmation": bool,
            "requires_human": bool,
            "risk_level": str,
            "reason": str (if not allowed)
        }
    """
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM policy_actions WHERE action_type = ?", (action_type,))
        row = cur.fetchone()
        if not row:
            return {
                "allowed": False,
                "reason": f"Action '{action_type}' not found in policy database",
                "requires_human": True,
            }
        row = dict(row)
        config = json.loads(row.get("config_json") or "{}")
        return {
            "allowed": bool(row["allowed_for_agent"]),
            "requires_confirmation": bool(row["requires_confirmation"]),
            "requires_human": bool(row["requires_human"]),
            "risk_level": row["risk_level"],
            "description": row.get("description"),
            "reason": config.get("reason") if not row["allowed_for_agent"] else None,
        }
    finally:
        conn.close()


def check_access_eligibility(user: dict, resource: str, tier: str) -> dict:
    """
    Check if a user is eligible for a given resource/tier combination.
    
    Returns:
        {
            "eligible": bool,
            "auto_grantable": bool,
            "requires_approval_from": list,
            "rejection_reason": str (if not eligible),
            "manager_notification": bool
        }
    """
    policy = _load_policy()
    actions = policy.get("actions", {})
    request_policy = actions.get("submit_access_request", {})

    dept = user.get("department", "")
    level = user.get("level", "L1")
    is_probationary = user.get("probationary", False)

    # Check auto-grantable resources
    for auto_res in request_policy.get("auto_grantable_resources", []):
        if auto_res["resource"] == tier or (resource in tier):
            # Department eligibility
            eligible_depts = auto_res.get("eligible_departments", [])
            if eligible_depts != ["*"] and dept not in eligible_depts:
                return {
                    "eligible": False,
                    "auto_grantable": False,
                    "rejection_reason": (
                        f"Department '{dept}' is not eligible for {tier}. "
                        f"Eligible departments: {', '.join(eligible_depts)}"
                    ),
                }

            # ineligible conditions
            ineligible = auto_res.get("ineligible_if", [])
            if "probationary" in ineligible and is_probationary:
                return {
                    "eligible": False,
                    "auto_grantable": False,
                    "rejection_reason": (
                        f"User is in probationary period. Access to {tier} can be provisioned "
                        f"after probation ends on {user.get('probation_end_date', 'end of probationary period')}."
                    ),
                }

            return {
                "eligible": True,
                "auto_grantable": True,
                "requires_approval_from": [],
                "manager_notification": auto_res.get("requires_manager_notification", False),
            }

    # Check human-approval resources
    for human_res in request_policy.get("requires_human_approval_resources", []):
        if human_res["resource"] == tier or tier in human_res["resource"]:
            # Level eligibility
            eligible_levels = human_res.get("eligible_levels", [])
            if eligible_levels and level not in eligible_levels:
                return {
                    "eligible": False,
                    "auto_grantable": False,
                    "rejection_reason": (
                        f"Level '{level}' is not eligible for {tier}. "
                        f"This access requires level: {', '.join(eligible_levels)}"
                    ),
                }
            return {
                "eligible": True,
                "auto_grantable": False,
                "requires_approval_from": human_res.get("requires", ["manager"]),
                "manager_notification": True,
            }

    # Unknown resource — default to requiring human review
    return {
        "eligible": True,
        "auto_grantable": False,
        "requires_approval_from": ["it_manager"],
        "manager_notification": True,
        "note": f"Resource '{tier}' not in standard policy. Routing to IT for manual review.",
    }


def should_escalate(case_state: dict) -> tuple[bool, str]:
    """
    Check guardrail conditions to determine if a case should be escalated.
    
    Returns (should_escalate: bool, reason: str)
    """
    policy = _load_policy()
    guardrails = policy.get("guardrails", {})

    tool_call_count = case_state.get("tool_call_count", 0)
    turn_count = case_state.get("turn_count", 0)
    max_tool_calls = guardrails.get("max_tool_calls_per_turn", 5)
    max_turns = guardrails.get("max_turns_before_escalation", 10)

    if tool_call_count >= max_tool_calls:
        return True, f"Tool call budget exhausted ({tool_call_count}/{max_tool_calls})"

    if turn_count >= max_turns:
        return True, f"Max turn limit reached ({turn_count}/{max_turns})"

    if case_state.get("consecutive_failed_resolutions", 0) >= 2:
        return True, "Two consecutive resolution attempts failed"

    if case_state.get("security_event_suspected"):
        return True, "Potential security event detected — requires human investigation"

    if case_state.get("user_requested_human"):
        return True, "User explicitly requested human assistance"

    return False, ""
