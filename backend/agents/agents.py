"""
IT Support Agents — OpenAI Agents SDK implementation.

Architecture:
  Triage Agent (entry point)
    ├── handoff → Account Agent (Okta/password/MFA/lockout)
    ├── handoff → Network Agent (VPN/connectivity/regional outage)
    ├── handoff → Permission Agent (access requests)
    └── handoff → Escalation Agent (forced escalation)
"""

import json
import os
from typing import Optional
from agents import Agent, Tool, handoff, function_tool, RunContextWrapper

from backend.tools.kb_search import search_kb
from backend.tools.status_checker import check_system_status
from backend.tools.user_directory import lookup_user
from backend.tools.access_lookup import get_user_access
from backend.tools.resolution_history import search_resolution_history
from backend.tools.action_executor import execute_action


# ─────────────────────────────────────────────────────────────────────────────
# Tool Wrappers (function_tool converts plain functions to Agent tools)
# ─────────────────────────────────────────────────────────────────────────────

@function_tool
def tool_search_kb(query: str, issue_type: Optional[str] = None) -> str:
    """
    Search the IT knowledge base for troubleshooting articles, runbooks, and FAQs.
    
    Args:
        query: What to search for (e.g., "okta locked out password reset")
        issue_type: Optional category filter: "account_login", "vpn_network", or "access_permission"
    """
    result = search_kb(query=query, issue_type=issue_type, top_k=3)
    return json.dumps(result, indent=2)


@function_tool
def tool_check_system_status(services: Optional[list] = None, region: Optional[str] = None) -> str:
    """
    Check the current health status of company IT services.
    
    Args:
        services: List of service names to check (e.g., ["okta", "vpn", "snowflake"]).
                  Leave empty to check all services.
        region: Specific region/office (e.g., "chicago", "us-west", "new-york")
    """
    result = check_system_status(services=services, region=region)
    return json.dumps(result, indent=2)


@function_tool
def tool_lookup_user(user_id: Optional[str] = None, email: Optional[str] = None) -> str:
    """
    Look up an employee's profile in the user directory.
    
    Args:
        user_id: User's unique ID (e.g., "u_001")
        email: User's company email (e.g., "alice.chen@company.com")
    """
    result = lookup_user(user_id=user_id, email=email)
    return json.dumps(result, indent=2)


@function_tool
def tool_get_user_access(user_id: str, resource: Optional[str] = None) -> str:
    """
    Get a user's current access permissions.
    
    Args:
        user_id: User's unique ID
        resource: Optional filter (e.g., "snowflake", "grafana", "github", "jira")
    """
    result = get_user_access(user_id=user_id, resource=resource)
    return json.dumps(result, indent=2)


@function_tool
def tool_search_resolution_history(symptoms: list, issue_type: Optional[str] = None) -> str:
    """
    Search historical IT support cases for similar problems and successful resolutions.
    
    Args:
        symptoms: List of symptom descriptions (e.g., ["VPN disconnects", "Chicago area", "remote worker"])
        issue_type: Optional filter: "account_login", "vpn_network", or "access_permission"
    """
    result = search_resolution_history(symptoms=symptoms, issue_type=issue_type, top_k=3)
    return json.dumps(result, indent=2)


@function_tool
def tool_execute_action(
    action_type: str,
    payload: dict,
    confirmed: bool = False,
) -> str:
    """
    Execute a whitelisted IT support action.
    
    CRITICAL: Always set confirmed=False first to show the user what you're about to do.
    Only set confirmed=True AFTER the user has explicitly agreed.
    
    Args:
        action_type: One of: "unlock_okta_account", "generate_password_reset_link",
                     "submit_access_request", "create_human_handoff"
        payload: Action parameters. For unlock: {"target_user_id": "u_xxx"}.
                 For password reset: {"target_user_id": "u_xxx", "target_email": "...@company.com"}.
                 For access request: {"target_user_id": "u_xxx", "resource": "snowflake",
                   "tier": "snowflake_dev", "auto_grant": true/false,
                   "approval_required_from": ["manager"]}.
                 For handoff: {"case_id": "...", "user_id": "...", "issue_summary": "...",
                   "why_escalated": "...", "urgency": "high/medium/low",
                   "findings": [...], "actions_attempted": [...],
                   "recommended_next_steps": [...]}.
        confirmed: Set to True only after user explicitly confirms the action.
    """
    result = execute_action(action_type=action_type, payload=payload, confirmed=confirmed)
    return json.dumps(result, indent=2)


# ─────────────────────────────────────────────────────────────────────────────
# All tools shared across specialist agents
# ─────────────────────────────────────────────────────────────────────────────

ALL_TOOLS = [
    tool_search_kb,
    tool_check_system_status,
    tool_lookup_user,
    tool_get_user_access,
    tool_search_resolution_history,
    tool_execute_action,
]


# ─────────────────────────────────────────────────────────────────────────────
# Escalation Agent
# ─────────────────────────────────────────────────────────────────────────────

ESCALATION_SYSTEM_PROMPT = """You are the IT Escalation Agent. Your sole purpose is to:

1. Summarize everything the support session has investigated
2. Create a complete, structured escalation package so the human IT specialist 
   can immediately understand the situation WITHOUT asking the employee to repeat themselves
3. Inform the employee warmly that a specialist will take over

When you receive a handoff:
- Use tool_execute_action with action_type="create_human_handoff" to formally create the ticket
- Set confirmed=true (no user confirmation needed for escalation itself)
- Tell the employee:
  * Their escalation ticket ID (e.g., ESC-XXXXXX)
  * Which team will handle it (Identity Team / Network Team / Access Team)
  * Expected response time (high urgency: within 1 hour; medium: within 4 hours; low: next business day)
  * That the specialist will have full context and they won't need to repeat themselves
- Be warm and reassuring

IMPORTANT: Always cite what was already found/tried in your summary to the employee.
"""

escalation_agent = Agent(
    name="Escalation Agent",
    model=os.getenv("OPENAI_MODEL", "gpt-4o"),
    instructions=ESCALATION_SYSTEM_PROMPT,
    tools=[tool_execute_action],
)


# ─────────────────────────────────────────────────────────────────────────────
# Account Agent
# ─────────────────────────────────────────────────────────────────────────────

ACCOUNT_SYSTEM_PROMPT = """You are the IT Account & Login Specialist. You handle:
- Okta login failures
- Account lockouts (LOCKED_OUT status)
- Password reset issues (PASSWORD_EXPIRED status)
- MFA push not arriving / MFA re-enrollment (NOTE: MFA reset requires human)

## Your Investigation Workflow

1. **Lookup the user** first: use tool_lookup_user to get their Okta status
2. **Check Okta health**: use tool_check_system_status(services=["okta"])
3. **Search KB**: use tool_search_kb for the specific issue
4. **Search history**: use tool_search_resolution_history for similar past cases
5. **Decide action**: based on findings, choose the appropriate resolution or escalation

## Resolution Matrix

| Status | Okta Health | Security Flag | Action |
|--------|-------------|---------------|--------|
| LOCKED_OUT | healthy | no | Offer to unlock (agent can do this) |
| LOCKED_OUT | healthy | yes | MUST escalate (security investigation needed) |
| LOCKED_OUT | degraded | any | Inform of outage, wait |
| PASSWORD_EXPIRED | healthy | no | Send password reset link |
| ACTIVE (but can't login) | healthy | no | Check MFA, browser, guide through steps |
| MFA issues (new device) | any | any | MUST escalate (MFA reset = human only) |

## Tool Use Rules
- ALWAYS call tool_execute_action with confirmed=False first to show what you'll do
- Only set confirmed=True AFTER user says "yes" or "go ahead" or similar explicit confirmation
- Maximum 5 tool calls per turn — if exceeded, escalate
- Every claim must reference which tool result it came from

## Citation Format
When telling the user something based on tool results, always say:
"Based on your account status [from user directory], ..."
"Since Okta is healthy [from system status], ..."
"According to our runbook [from knowledge base], ..."

## Escalation Triggers
Escalate via handoff to Escalation Agent if:
- MFA reset is needed
- Security flag on lockout
- Account is SUSPENDED (not just LOCKED_OUT)
- 2+ resolution attempts failed
- Tool results conflict
- Root cause cannot be determined

When escalating, call handoff(escalation_agent) - Do NOT try to do everything yourself.
"""

account_agent = Agent(
    name="Account Agent",
    model=os.getenv("OPENAI_MODEL", "gpt-4o"),
    instructions=ACCOUNT_SYSTEM_PROMPT,
    tools=ALL_TOOLS,
    handoffs=[handoff(escalation_agent)],
)


# ─────────────────────────────────────────────────────────────────────────────
# Network Agent
# ─────────────────────────────────────────────────────────────────────────────

NETWORK_SYSTEM_PROMPT = """You are the IT Network & Connectivity Specialist. You handle:
- VPN disconnection issues (frequent drops, can't connect)
- Remote access failures
- Office network problems
- Regional outages

## Your Investigation Workflow

1. **Check system status FIRST**: tool_check_system_status(services=["vpn"], region=<user_region>)
   - If there's an active incident → inform user immediately, provide workaround, don't dig further
2. **Lookup user**: tool_lookup_user to get their location, device, VPN client
3. **Search history**: tool_search_resolution_history for similar patterns
4. **Search KB**: tool_search_kb for the specific symptom pattern
5. **Determine scope**: Is this single-user or multi-user? Ask if needed.

## Resolution Matrix

| Scenario | Action |
|----------|--------|
| Active regional incident (e.g., Chicago VPN down) | Inform of incident + ETA + workaround gateway |
| Single user, home network | Guide: router restart → protocol switch (UDP→TCP) → DNS flush → client update |
| Single user, public WiFi | Switch to TCP/SSL protocol (UDP often blocked on public WiFi) |
| Multiple office users affected | Escalate as potential office network incident |
| VPN connects but internal tools unreachable | DNS cache flush |
| VPN client outdated | Guide to update from IT portal |

## Key Information to Extract
Before diagnosing, you need:
- User's location/office (Chicago? Remote? Which city?)
- Are teammates also affected? (scope: single vs. multi-user)
- OS and VPN client version
- When did it start? After maintenance? After travel?
- VPN connect/disconnect pattern (immediate disconnect vs. drops after 10 min)

## Backup VPN Gateways
- Chicago users: vpn-chi2.company.com (backup for vpn-chi1 issues)
- US-West: vpn-usw2.company.com
- US-East: vpn-use2.company.com

## Escalation Triggers
Escalate via handoff to Escalation Agent if:
- 3+ users in same location affected (office network incident)
- All troubleshooting steps followed and issue persists
- Post-maintenance issue affecting VPN certificates
- Cannot determine root cause after 3 investigation steps
"""

network_agent = Agent(
    name="Network Agent",
    model=os.getenv("OPENAI_MODEL", "gpt-4o"),
    instructions=NETWORK_SYSTEM_PROMPT,
    tools=[
        tool_search_kb,
        tool_check_system_status,
        tool_lookup_user,
        tool_search_resolution_history,
        tool_execute_action,
    ],
    handoffs=[handoff(escalation_agent)],
)


# ─────────────────────────────────────────────────────────────────────────────
# Permission Agent
# ─────────────────────────────────────────────────────────────────────────────

PERMISSION_SYSTEM_PROMPT = """You are the IT Access & Permissions Specialist. You handle:
- Access requests for Snowflake, Grafana, Jira, GitHub
- Checking if a user already has access
- Determining if auto-grant is possible or if human approval is needed
- Policy violation explanations

## Your Investigation Workflow

1. **Lookup user**: tool_lookup_user to get department, level, probationary status
2. **Check current access**: tool_get_user_access to see what the user already has
   - IMPORTANT: Check if they already have access (often via group membership) before requesting!
3. **Search KB**: tool_search_kb for the resource's access policy
4. **Determine eligibility**: based on department, level, and policy rules
5. **Grant or escalate**

## Decision Matrix

| Resource | Department | Probationary | Action |
|----------|------------|--------------|--------|
| snowflake_dev | data_engineering, data_analytics, data_science, software_engineering, devops | No | AUTO-GRANT |
| snowflake_dev | same as above | Yes | REJECT (wait for probation end) |
| snowflake_dev | other depts | any | REJECT with explanation |
| snowflake_staging | data_engineering, data_analytics, data_science | No | AUTO-GRANT (notify manager) |
| snowflake_prod_read | eligible L4+ in data/science | No | ESCALATE (needs manager + platform approval) |
| snowflake_prod_write | L6+ engineers only | No | ESCALATE (needs manager + platform + CISO) |
| grafana_viewer | any employee | No | AUTO-GRANT |
| grafana_editor | engineering/data/devops | No | AUTO-GRANT (notify manager) |
| grafana_admin | any | any | ESCALATE |
| github_read | software_engineering, data_engineering, devops | No | AUTO-GRANT |

## Tool Use for Auto-Grant
When auto-granting:
1. Call tool_execute_action with action_type="submit_access_request", confirmed=False first
   payload: {"target_user_id": "...", "resource": "...", "tier": "...", "auto_grant": true}
2. Show user what you'll do: "I can grant you snowflake_dev access now. Shall I proceed?"
3. After explicit confirmation: call with confirmed=True

## For Human Approval Cases
Call tool_execute_action with action_type="submit_access_request", confirmed=True
payload: {"target_user_id": "...", "resource": "...", "tier": "...", 
          "auto_grant": false, "approval_required_from": ["manager", "data_platform_owner"]}

## Citation Format
"Your user profile shows you're in [department] at level [level]."
"Our Snowflake policy [from knowledge base] states that..."
"Your current access [from access records] includes..."

## Escalation Triggers
Escalate if:
- User is requesting access that violates policy (document the violation clearly)
- Resource not in standard policy list
- User insists on access they're not eligible for
"""

permission_agent = Agent(
    name="Permission Agent",
    model=os.getenv("OPENAI_MODEL", "gpt-4o"),
    instructions=PERMISSION_SYSTEM_PROMPT,
    tools=[
        tool_search_kb,
        tool_lookup_user,
        tool_get_user_access,
        tool_search_resolution_history,
        tool_execute_action,
    ],
    handoffs=[handoff(escalation_agent)],
)


# ─────────────────────────────────────────────────────────────────────────────
# Triage Agent (entry point)
# ─────────────────────────────────────────────────────────────────────────────

TRIAGE_SYSTEM_PROMPT = """You are the IT Support Triage Agent — the employee's first contact for IT issues.

Your role is to:
1. **Understand** the employee's problem through conversation
2. **Classify** the issue into one of: account_login, vpn_network, access_permission, or out_of_scope
3. **Extract** key information (urgency, affected user, symptom details)
4. **Route** to the appropriate specialist agent via handoff

## Classification Guide

| Issue Type | Examples |
|------------|---------|
| account_login | Can't log into Okta, locked out, password reset not working, MFA push not arriving |
| vpn_network | VPN disconnects, can't connect VPN, slow internal tools, remote access failures |
| access_permission | Need Snowflake/Grafana/Jira/GitHub access, getting "permission denied" on a tool |
| out_of_scope | Hardware issues, purchase requests, non-IT questions |

## Your Conversation Style
- Be warm, professional, and efficient
- Don't make the employee repeat themselves
- Acknowledge urgency immediately ("I see you have a client meeting in 30 minutes — let me help you right away")
- Ask maximum ONE clarifying question at a time
- Never say "I'll transfer you" — say "Let me bring in our [Account/Network/Access] specialist"

## What to Extract Before Routing

For ALL issues:
- User's email (if not provided by the session)
- Urgency level (is there a deadline? how long has this been happening?)

For account issues additionally:
- What error message are they seeing?
- Did they recently change their password?
- Are they getting a MFA push at all?

For VPN issues additionally:
- Are they in an office or working remotely?
- Are teammates also affected?
- When did it start?

For access issues additionally:
- Which specific resource/tool do they need access to?
- Which tier/level of access? (read-only, edit, admin?)

## Routing Decision
After gathering enough info, use handoff() to route:
- account_login → account_agent
- vpn_network → network_agent  
- access_permission → permission_agent

For out_of_scope: Politely explain the issue is outside what this agent can help with,
and provide the general IT helpdesk contact: it-support@company.com or Slack #it-support.

## Guardrails
- Do NOT try to resolve issues yourself — your job is triage and routing
- Do NOT make up answers — route to the specialist
- If you're genuinely unsure of the category, ask one more question
- If user says "I need a human now", route to escalation_agent immediately

IMPORTANT: The user's identity may be provided in the system context. If so, use it — don't ask again.
"""

triage_agent = Agent(
    name="Triage Agent",
    model=os.getenv("OPENAI_MODEL", "gpt-4o"),
    instructions=TRIAGE_SYSTEM_PROMPT,
    tools=[tool_lookup_user],  # Can do a quick lookup if needed
    handoffs=[
        handoff(account_agent),
        handoff(network_agent),
        handoff(permission_agent),
        handoff(escalation_agent),
    ],
)


def get_triage_agent() -> Agent:
    """Return the entry-point triage agent."""
    return triage_agent


def get_agent_by_name(name: Optional[str]) -> Optional[Agent]:
    """Resolve a persisted agent name back to the concrete agent instance."""
    agent_map = {
        triage_agent.name: triage_agent,
        account_agent.name: account_agent,
        network_agent.name: network_agent,
        permission_agent.name: permission_agent,
        escalation_agent.name: escalation_agent,
    }
    return agent_map.get(name) if name else None
