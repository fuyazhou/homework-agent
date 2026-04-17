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
from pathlib import Path
from typing import Optional
from agents import Agent, Tool, handoff, function_tool, RunContextWrapper

PROMPTS_DIR = Path(__file__).parent / "prompts"

def load_prompt(filename: str) -> str:
    with open(PROMPTS_DIR / filename, "r", encoding="utf-8") as f:
        return f.read()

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
def tool_check_system_status(services: Optional[list[str]] = None, region: Optional[str] = None) -> str:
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
def tool_search_resolution_history(symptoms: list[str], issue_type: Optional[str] = None) -> str:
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
    payload: str,
    confirmed: bool = False,
) -> str:
    """
    Execute a whitelisted IT support action.
    
    CRITICAL: Always set confirmed=False first to show the user what you're about to do.
    Only set confirmed=True AFTER the user has explicitly agreed.
    
    Args:
        action_type: One of: "unlock_okta_account", "generate_password_reset_link",
                     "submit_access_request", "create_human_handoff"
        payload: A JSON-encoded string of action parameters. For unlock: '{"target_user_id": "u_xxx"}'.
                 For password reset: '{"target_user_id": "u_xxx", "target_email": "...@company.com"}'.
                 For access request: '{"target_user_id": "u_xxx", "resource": "snowflake"}'.
        confirmed: Set to True only after user explicitly confirms the action.
    """
    try:
        parsed_payload = json.loads(payload) if isinstance(payload, str) else payload
    except Exception as e:
        return json.dumps({"error": f"Invalid JSON in payload: {str(e)}"})
        
    result = execute_action(action_type=action_type, payload=parsed_payload, confirmed=confirmed)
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

ESCALATION_SYSTEM_PROMPT = load_prompt("escalation.md")

escalation_agent = Agent(
    name="Escalation Agent",
    model=os.getenv("OPENAI_MODEL", "gpt-4o"),
    instructions=ESCALATION_SYSTEM_PROMPT,
    tools=[tool_execute_action],
)


# ─────────────────────────────────────────────────────────────────────────────
# Account Agent
# ─────────────────────────────────────────────────────────────────────────────

ACCOUNT_SYSTEM_PROMPT = load_prompt("account.md")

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

NETWORK_SYSTEM_PROMPT = load_prompt("network.md")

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

PERMISSION_SYSTEM_PROMPT = load_prompt("permission.md")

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

TRIAGE_SYSTEM_PROMPT = load_prompt("triage.md")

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
