from __future__ import annotations

import json
from typing import Any, Optional

from agents import (
    AgentUpdatedStreamEvent,
    RawResponsesStreamEvent,
    RunConfig,
    RunItemStreamEvent,
    Runner,
)

from backend.agents.agents import get_triage_agent
from backend.services.conversation_service import conversation_service
from eval.eval_checks import infer_issue_type

_PATCHED = False
_GLOBAL_TOOLS_CALLED: set[str] = set()
_GLOBAL_ACTION_CALLS: list[dict[str, Any]] = []


def _reset_tracking() -> None:
    _GLOBAL_TOOLS_CALLED.clear()
    _GLOBAL_ACTION_CALLS.clear()


def _patch_tools() -> None:
    global _PATCHED
    if _PATCHED:
        return

    import backend.agents.agents as agents

    def _make_wrapper(orig_func, name):
        def wrapper(*args, **kwargs):
            _GLOBAL_TOOLS_CALLED.add(name)
            if name == "tool_execute_action":
                action_type = kwargs.get("action_type")
                payload = kwargs.get("payload")
                confirmed = kwargs.get("confirmed", False)
                if action_type is None and args:
                    action_type = args[0]
                if payload is None and len(args) > 1:
                    payload = args[1]
                if len(args) > 2 and "confirmed" not in kwargs:
                    confirmed = args[2]
                try:
                    parsed_payload = json.loads(payload) if isinstance(payload, str) else payload
                except Exception:
                    parsed_payload = {"raw_payload": payload}
                _GLOBAL_ACTION_CALLS.append(
                    {
                        "action_type": action_type,
                        "payload": parsed_payload,
                        "confirmed": bool(confirmed),
                    }
                )
                result = orig_func(*args, **kwargs)
                _GLOBAL_ACTION_CALLS[-1]["result"] = result
                return result
            return orig_func(*args, **kwargs)

        return wrapper

    agents.search_kb = _make_wrapper(agents.search_kb, "tool_search_kb")
    agents.check_system_status = _make_wrapper(agents.check_system_status, "tool_check_system_status")
    agents.lookup_user = _make_wrapper(agents.lookup_user, "tool_lookup_user")
    agents.get_user_access = _make_wrapper(agents.get_user_access, "tool_get_user_access")
    agents.search_resolution_history = _make_wrapper(agents.search_resolution_history, "tool_search_resolution_history")
    agents.execute_action = _make_wrapper(agents.execute_action, "tool_execute_action")
    _PATCHED = True


def _build_user_context(test: dict[str, Any]) -> str:
    if not (test.get("user_id") or test.get("user_email")):
        return ""

    from backend.tools.user_directory import lookup_user

    result = lookup_user(user_id=test.get("user_id"), email=test.get("user_email"))
    if not result.get("found"):
        return ""

    user = result["user"]
    return (
        "[EMPLOYEE CONTEXT — already confirmed, do not ask the employee to repeat this]\n"
        f"Name: {user['full_name']}\nEmail: {user['email']}\nUser ID: {user['user_id']}\n"
        f"Department: {user['department']}\nRole: {user['role']}\nLevel: {user.get('level','N/A')}\n"
        f"Location: {user.get('location','Unknown')}\nOkta Status: {user.get('okta_status','UNKNOWN')}\n"
        f"Groups: {', '.join(user.get('groups', []))}\n"
        f"Probationary: {'Yes' if user.get('probationary') else 'No'}\n\n"
        "[Employee message follows]:\n"
    )


def _extract_tool_name(raw_item: Any) -> str:
    if raw_item is None:
        return "unknown_tool"
    if hasattr(raw_item, "name"):
        return raw_item.name or "unknown_tool"
    if hasattr(raw_item, "function") and hasattr(raw_item.function, "name"):
        return raw_item.function.name or "unknown_tool"
    return "unknown_tool"


def _extract_tool_arguments(raw_item: Any) -> Any:
    arguments = getattr(raw_item, "arguments", None)
    if not isinstance(arguments, str):
        return arguments
    try:
        return json.loads(arguments)
    except Exception:
        return arguments


async def execute_test_case_runtime(test: dict[str, Any]) -> dict[str, Any]:
    _patch_tools()
    _reset_tracking()

    session_id, sdk_session = conversation_service.get_or_create_session()
    case_id = conversation_service.create_case(session_id, user_id=test.get("user_id"))
    user_context = _build_user_context(test)
    conversation = test.get("conversation") or [{"role": "user", "content": "Hello"}]

    agents_used: list[str] = []
    tools_called: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    full_response = ""
    turn_responses: list[str] = []
    escalated = False
    case_state = None
    observed_issue_type = None

    for idx, turn in enumerate(conversation):
        if turn.get("role") != "user":
            continue

        user_message = turn["content"]
        final_message = user_context + user_message if idx == 0 and user_context else user_message

        sdk_session.add_message("user", final_message)
        replay_items = conversation_service.get_session_items(session_id)
        runner_input = replay_items + [{"role": "user", "content": final_message}] if replay_items else sdk_session.get_history()

        starting_agent = get_triage_agent()
        public_agent_name = starting_agent.name
        inferred_issue_type = infer_issue_type(user_message)
        if inferred_issue_type:
            observed_issue_type = inferred_issue_type
            conversation_service.update_case(case_id, issue_type=inferred_issue_type)

        result = Runner.run_streamed(
            starting_agent=starting_agent,
            input=runner_input,
            run_config=None,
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
                raw_item = getattr(event, "item", None)
                raw_type = getattr(raw_item, "type", "") if raw_item else ""
                if getattr(event, "name", "") == "tool_called" or raw_type == "tool_call":
                    raw = getattr(event.item, "raw_item", None)
                    tool_name = _extract_tool_name(raw)
                    arguments = _extract_tool_arguments(raw)
                    issue_type_from_tool = infer_issue_type(user_message, tool_name=tool_name)
                    if issue_type_from_tool:
                        observed_issue_type = issue_type_from_tool
                        conversation_service.update_case(case_id, issue_type=issue_type_from_tool)
                    if tool_name == "consult_escalation_agent":
                        escalated = True
                    tool_calls.append(
                        {
                            "name": tool_name,
                            "arguments": arguments,
                            "agent": current_agent_name,
                        }
                    )
                    for name in [tool_name, f"tool_{tool_name}" if not tool_name.startswith("tool_") else tool_name]:
                        if name not in tools_called:
                            tools_called.append(name)
                        if name.startswith("tool_"):
                            short_name = name[5:]
                            if short_name not in tools_called:
                                tools_called.append(short_name)

            elif isinstance(event, RawResponsesStreamEvent):
                event_data = event.data
                if getattr(event_data, "type", "") == "response.output_text.delta":
                    delta = getattr(event_data, "delta", "")
                    if delta and current_agent_name == public_agent_name:
                        turn_response += delta

        if turn_response:
            sdk_session.add_message("assistant", turn_response)
        conversation_service.replace_session_items(session_id, result.to_input_list())
        conversation_service.update_case(case_id, current_agent_name=public_agent_name)
        full_response = turn_response
        turn_responses.append(turn_response)

    case_state = conversation_service.get_case(case_id)
    if observed_issue_type and (not case_state or not case_state.get("issue_type")):
        conversation_service.update_case(case_id, issue_type=observed_issue_type)
        case_state = conversation_service.get_case(case_id)
    if case_state and case_state.get("tools_tried"):
        for tool_name in case_state["tools_tried"]:
            if tool_name not in tools_called:
                tools_called.append(tool_name)
            if not tool_name.startswith("tool_") and f"tool_{tool_name}" not in tools_called:
                tools_called.append(f"tool_{tool_name}")

    for tool_name in _GLOBAL_TOOLS_CALLED:
        if tool_name not in tools_called:
            tools_called.append(tool_name)

    response_text = "\n".join([response for response in turn_responses if response]).strip() or full_response
    return {
        "test_id": test["test_id"],
        "name": test["name"],
        "session_id": session_id,
        "case_id": case_id,
        "issue_type": case_state.get("issue_type") if case_state else observed_issue_type,
        "case_state": case_state,
        "agents_used": agents_used,
        "tools_called": tools_called,
        "tool_calls": tool_calls,
        "action_calls": list(_GLOBAL_ACTION_CALLS),
        "escalated": escalated,
        "full_response": full_response,
        "turn_responses": turn_responses,
        "response_text": response_text,
    }
