"""
Helpers for classifying tool calls and generating UI-friendly summaries.
"""

from __future__ import annotations

import json
from typing import Any, Optional


TOOL_PRESENTATION = {
    "consult_account_agent": {
        "kind": "agent_handoff",
        "display_label": "Account Specialist",
        "target_agent_name": "Account Agent",
    },
    "consult_network_agent": {
        "kind": "agent_handoff",
        "display_label": "Network Specialist",
        "target_agent_name": "Network Agent",
    },
    "consult_permission_agent": {
        "kind": "agent_handoff",
        "display_label": "Permissions Specialist",
        "target_agent_name": "Permission Agent",
    },
    "consult_escalation_agent": {
        "kind": "agent_handoff",
        "display_label": "Escalation Specialist",
        "target_agent_name": "Escalation Agent",
    },
    "tool_search_kb": {
        "kind": "knowledge_search",
        "display_label": "Knowledge Base Search",
    },
    "tool_search_resolution_history": {
        "kind": "history_search",
        "display_label": "Resolution History Search",
    },
    "tool_check_system_status": {
        "kind": "status_check",
        "display_label": "System Status Check",
    },
    "tool_lookup_user": {
        "kind": "user_lookup",
        "display_label": "User Directory Lookup",
    },
    "tool_get_user_access": {
        "kind": "access_lookup",
        "display_label": "Access Lookup",
    },
    "tool_execute_action": {
        "kind": "action",
        "display_label": "Action Execution",
    },
}


def get_tool_presentation(tool_name: str) -> dict[str, Optional[str]]:
    config = TOOL_PRESENTATION.get(tool_name, {})
    label = config.get("display_label") or tool_name.replace("_", " ").strip().title()
    return {
        "kind": config.get("kind") or "tool",
        "display_label": label,
        "target_agent_name": config.get("target_agent_name"),
    }


def parse_tool_output(output: Any) -> Optional[dict[str, Any]]:
    if isinstance(output, dict):
        return output
    if isinstance(output, str):
        try:
            return json.loads(output)
        except json.JSONDecodeError:
            return None
    return None


def summarize_tool_output(tool_name: str, output: Any) -> Optional[dict[str, Any]]:
    data = parse_tool_output(output)
    if data is None:
        return None

    if tool_name == "tool_search_kb":
        articles = data.get("articles") or []
        count = data.get("articles_found", len(articles))
        items = [article.get("title") for article in articles[:3] if article.get("title")]
        return {
            "headline": f"{count} knowledge base article found" + ("" if count == 1 else "s"),
            "items": items,
            "meta": {
                "query": data.get("query"),
                "source": data.get("source"),
            },
        }

    if tool_name == "tool_search_resolution_history":
        cases = data.get("similar_cases") or []
        count = data.get("similar_cases_found", len(cases))
        first_case = cases[0] if cases else {}
        items = []
        if first_case.get("root_cause"):
            items.append(first_case["root_cause"])
        if first_case.get("resolution"):
            items.append(first_case["resolution"])
        return {
            "headline": f"{count} similar case found" + ("" if count == 1 else "s"),
            "items": items[:2],
            "meta": {
                "issue_type": data.get("issue_type_filter"),
                "escalation_likelihood": data.get("escalation_likelihood"),
                "source": data.get("source"),
            },
        }

    if tool_name == "tool_check_system_status":
        incidents = data.get("active_incidents") or []
        degraded = data.get("degraded_services") or []
        incident = incidents[0] if incidents else {}
        items = []
        if incident.get("summary"):
            items.append(incident["summary"])
        if incident.get("workaround"):
            items.append(f"Workaround: {incident['workaround']}")
        if data.get("all_healthy"):
            headline = "All checked services are healthy"
        else:
            headline = "Degraded service detected"
        return {
            "headline": headline,
            "items": items[:2],
            "meta": {
                "degraded_services": degraded,
                "source": data.get("source"),
            },
        }

    if tool_name == "tool_lookup_user":
        user = data.get("user") or {}
        items = [
            user.get("full_name"),
            user.get("department"),
            user.get("location"),
            user.get("okta_status"),
        ]
        return {
            "headline": "User found" if data.get("found") else "User not found",
            "items": [item for item in items if item][:3],
            "meta": {
                "source": data.get("source"),
                "found": data.get("found"),
            },
        }

    if tool_name == "tool_get_user_access":
        access = data.get("access_by_resource") or {}
        tiers = []
        for resource_entries in access.values():
            for entry in resource_entries:
                if entry.get("tier"):
                    tiers.append(entry["tier"])
        return {
            "headline": "Access already exists" if data.get("has_access") else "No active access found",
            "items": tiers[:3],
            "meta": {
                "pending_requests": len(data.get("pending_requests") or []),
                "resource_filter": data.get("resource_filter"),
                "source": data.get("source"),
            },
        }

    if tool_name == "tool_execute_action":
        action_result = data.get("result", data)
        headline = action_result.get("message") or data.get("message") or "Action processed"
        items = []
        if action_result.get("handoff_id"):
            items.append(f"Handoff: {action_result['handoff_id']}")
        if action_result.get("assigned_queue"):
            items.append(f"Queue: {action_result['assigned_queue']}")
        return {
            "headline": headline,
            "items": items,
            "meta": {
                "action_type": data.get("action_type"),
                "success": data.get("success"),
                "confirmation_required": data.get("confirmation_required"),
            },
        }

    if tool_name.startswith("consult_"):
        return {
            "headline": f"Delegated to {get_tool_presentation(tool_name)['display_label']}",
            "items": [],
            "meta": {
                "target_agent": get_tool_presentation(tool_name).get("target_agent_name"),
            },
        }

    return {
        "headline": "Tool completed",
        "items": [],
        "meta": {},
    }
