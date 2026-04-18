"""
Tool: execute_action — performs whitelisted IT actions with policy enforcement.
"""

import json
import uuid
from datetime import datetime
from typing import Optional
from backend.db.database import get_connection


ALLOWED_ACTIONS = {
    "unlock_okta_account",
    "generate_password_reset_link",
    "submit_access_request",
    "create_human_handoff",
}


def execute_action(
    action_type: str,
    payload: dict,
    confirmed: bool = False,
    case_id: Optional[str] = None,
    session_id: Optional[str] = None,
    user_id: Optional[str] = None,
    agent_name: Optional[str] = None,
) -> dict:
    """
    Execute a whitelisted IT support action after policy verification.
    """
    import os
    current_cwd = os.getcwd()
    print(f"[TOOL: execute_action] Current location (CWD): {current_cwd}")
    print(f"[TOOL: execute_action] Input: action_type='{action_type}', payload={payload}, confirmed={confirmed}")
    
    # ── Whitelist Check ──────────────────────────────────────────────────────
    if action_type not in ALLOWED_ACTIONS:
        return {
            "success": False,
            "action_type": action_type,
            "error": f"Action '{action_type}' is not in the allowed action whitelist. "
                     f"Allowed: {sorted(ALLOWED_ACTIONS)}",
            "requires_human": True,
        }

    conn = get_connection()
    try:
        cur = conn.cursor()

        # ── Policy Check ─────────────────────────────────────────────────────
        cur.execute("SELECT * FROM policy_actions WHERE action_type = ?", (action_type,))
        policy = cur.fetchone()
        if not policy:
            return {
                "success": False,
                "action_type": action_type,
                "error": "Action not found in policy database.",
            }

        policy = dict(policy)
        config = json.loads(policy.get("config_json") or "{}")

        if not policy["allowed_for_agent"]:
            return {
                "success": False,
                "action_type": action_type,
                "error": f"This action requires human IT admin intervention. Reason: {config.get('reason', 'Policy restriction')}",
                "requires_human": True,
                "escalation_recommended": True,
            }

        # ── Confirmation Gate ─────────────────────────────────────────────────
        if policy["requires_confirmation"] and not confirmed:
            return {
                "success": False,
                "confirmation_required": True,
                "action_type": action_type,
                "message": _get_confirmation_message(action_type, payload),
                "payload_preview": payload,
            }

        # ── Execute Action ────────────────────────────────────────────────────
        action_id = f"act_{uuid.uuid4().hex[:8]}"
        result = _execute(action_type, payload, action_id, cur)

        # ── Audit Log ─────────────────────────────────────────────────────────
        cur.execute("""
            INSERT INTO audit_log
              (case_id, session_id, user_id, action_type, action_input, action_result, agent_name)
            VALUES (?,?,?,?,?,?,?)
        """, (
            case_id, session_id, user_id,
            action_type,
            json.dumps(payload),
            json.dumps(result),
            agent_name or "it_support_agent",
        ))
        conn.commit()

        return {
            "success": True,
            "action_id": action_id,
            "action_type": action_type,
            "result": result,
            "audited": True,
            "timestamp": datetime.utcnow().isoformat() + "Z",
        }

    except Exception as e:
        return {
            "success": False,
            "action_type": action_type,
            "error": str(e),
        }
    finally:
        conn.close()


def _execute(action_type: str, payload: dict, action_id: str, cur) -> dict:
    """Dispatch to the specific action handler."""

    if action_type == "unlock_okta_account":
        target_user_id = payload.get("target_user_id")
        if not target_user_id:
            return {"error": "target_user_id required"}
        # Simulate unlocking the account in the DB
        cur.execute(
            "UPDATE users SET okta_status = 'ACTIVE', okta_failed_attempts = 0, okta_locked_at = NULL WHERE user_id = ?",
            (target_user_id,)
        )
        return {
            "action": "unlock_okta_account",
            "target_user_id": target_user_id,
            "new_status": "ACTIVE",
            "message": "Account unlocked successfully. User can now attempt to log in.",
            "next_steps": [
                "Ask user to open a new Incognito/Private browser window",
                "Navigate to https://company.okta.com",
                "Enter credentials carefully (avoid browser auto-fill)",
                "Complete MFA verification",
            ],
        }

    elif action_type == "generate_password_reset_link":
        target_user_id = payload.get("target_user_id")
        target_email = payload.get("target_email")
        if not target_user_id and not target_email:
            return {"error": "target_user_id or target_email required"}
        # Simulate generating reset token
        token = uuid.uuid4().hex
        return {
            "action": "generate_password_reset_link",
            "target_user_id": target_user_id,
            "reset_link_sent_to": target_email or f"user {target_user_id}'s email",
            "expires_in_minutes": 60,
            "message": "Password reset email sent. Link expires in 60 minutes and is single-use.",
            "instructions": [
                "Check email inbox (and spam/junk folder)",
                "Click the reset link within 60 minutes",
                "Choose a new password (min 12 chars, upper+lower+number+special)",
                "Cannot reuse last 5 passwords",
                "After reset, clear browser cache and use Incognito window to log in",
            ],
        }

    elif action_type == "submit_access_request":
        target_user_id = payload.get("target_user_id")
        resource = payload.get("resource")
        tier = payload.get("tier")
        justification = payload.get("justification", "Standard role-based access request")
        auto_grant = payload.get("auto_grant", False)

        if not target_user_id or not resource:
            return {"error": "target_user_id and resource required"}

        ticket_id = f"REQ-{uuid.uuid4().hex[:6].upper()}"

        if auto_grant:
            # Simulate auto-provisioning
            cur.execute("""
                INSERT INTO access_records (user_id, resource, tier, granted_at, granted_by)
                VALUES (?, ?, ?, datetime('now'), 'it_support_agent')
            """, (target_user_id, resource, tier or "viewer"))
            return {
                "action": "submit_access_request",
                "ticket_id": ticket_id,
                "target_user_id": target_user_id,
                "resource": resource,
                "tier": tier,
                "status": "auto_granted",
                "message": f"Access to {resource} ({tier}) has been automatically provisioned.",
                "effective_in": "2-5 minutes",
                "confirmation_email": "Sent to user's company email",
            }
        else:
            cur.execute("""
                INSERT INTO pending_access_requests (user_id, resource, tier, requested_at, status, reason)
                VALUES (?, ?, ?, datetime('now'), 'pending_approval', ?)
            """, (target_user_id, resource, tier or "viewer", justification))
            return {
                "action": "submit_access_request",
                "ticket_id": ticket_id,
                "target_user_id": target_user_id,
                "resource": resource,
                "tier": tier,
                "status": "pending_approval",
                "message": f"Access request for {resource} ({tier}) submitted for human approval.",
                "approval_required_from": payload.get("approval_required_from", ["manager"]),
                "estimated_timeline": "1-2 business days",
            }

    elif action_type == "create_human_handoff":
        handoff = {
            "handoff_id": f"ESC-{uuid.uuid4().hex[:6].upper()}",
            "case_id": payload.get("case_id"),
            # ── Core structured handoff package ──────────────────────────────
            "user_summary": payload.get("user_summary", payload.get("issue_summary", "")),
            "user_profile": payload.get("user_profile", {}),
            "conversation_summary": payload.get("conversation_summary", []),
            "tools_used": payload.get("tools_used", []),
            "findings": payload.get("findings", []),
            "actions_attempted": payload.get("actions_attempted", []),
            "why_escalated": payload.get("why_escalated", ""),
            "recommended_next_steps_for_human": payload.get(
                "recommended_next_steps_for_human",
                payload.get("recommended_next_steps", []),
            ),
            # ── Routing metadata ─────────────────────────────────────────────
            "urgency": payload.get("urgency", "medium"),
            "issue_type": payload.get("issue_type"),
            "assigned_queue": _get_queue(payload.get("issue_type")),
            "created_at": datetime.utcnow().isoformat() + "Z",
            "message": "Escalation package created. Human IT specialist has been notified.",
        }
        return handoff

    return {"error": f"Unknown action: {action_type}"}


def _get_queue(issue_type: Optional[str]) -> str:
    queues = {
        "account_login": "IT-Identity-Team",
        "vpn_network": "IT-Network-Team",
        "access_permission": "IT-Access-Team",
    }
    return queues.get(issue_type or "", "IT-General-Support")


def _get_confirmation_message(action_type: str, payload: dict) -> str:
    messages = {
        "unlock_okta_account": (
            f"I'm about to unlock the Okta account for user {payload.get('target_user_id', 'the specified user')}. "
            "This will allow them to log in again. Shall I proceed?"
        ),
        "generate_password_reset_link": (
            f"I'm about to send a password reset email to {payload.get('target_email', 'the user')}. "
            "The link will expire in 60 minutes. Shall I proceed?"
        ),
        "submit_access_request": (
            f"I'm about to submit an access request for {payload.get('resource')} "
            f"({payload.get('tier')}) for user {payload.get('target_user_id')}. Shall I proceed?"
        ),
    }
    return messages.get(action_type, f"Confirm executing action: {action_type}")
