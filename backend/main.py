"""
IT Support Agent — FastAPI Backend
Main entry point for the API gateway and streaming chat.

Compatible with openai-agents==0.14.1
"""

import json
import logging
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import AsyncGenerator, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from openinference.instrumentation import using_attributes
from pydantic import BaseModel

load_dotenv()

# ── Logging ──────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# ── Validate OPENAI_API_KEY ───────────────────────────────────────────────────
if not os.getenv("OPENAI_API_KEY"):
    raise RuntimeError(
        "OPENAI_API_KEY is not set. Copy .env.example to .env and add your key."
    )

# ── Import agents (after env is loaded) ──────────────────────────────────────
from agents import Runner, trace
from agents import RawResponsesStreamEvent, RunItemStreamEvent, AgentUpdatedStreamEvent
from agents.exceptions import InputGuardrailTripwireTriggered, OutputGuardrailTripwireTriggered

from backend.agents.agents import get_triage_agent
from backend.services.guardrails import guardrails_service
from backend.db.database import init_db
from backend.db.seed import seed_all
from backend.services.conversation_service import conversation_service
from backend.services.tool_presenter import get_tool_presentation, summarize_tool_output
from backend.tracing.phoenix_setup import setup_phoenix_tracing
from backend.tracing.phoenix_trace_enrichment import (
    build_phoenix_input_metadata,
    set_phoenix_output_metadata,
)

TRACE_WORKFLOW_NAME = "it_support_chat"


# ── App Lifespan ──────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("🚀 Starting IT Support Agent backend...")

    # Ensure base schema and migrations run before any writes.
    init_db()

    # Seed DB (idempotent)
    seed_all()

    # Start Phoenix tracing
    tracer_provider, phoenix_url = setup_phoenix_tracing()
    app.state.tracer_provider = tracer_provider
    if phoenix_url:
        app.state.phoenix_url = phoenix_url
        logger.info(f"🔭 Phoenix UI: {phoenix_url}")
    else:
        app.state.phoenix_url = None

    logger.info("✅ IT Support Agent ready!")
    yield
    if tracer_provider:
        tracer_provider.shutdown()
    logger.info("🛑 Shutting down IT Support Agent backend.")


# ── FastAPI App ───────────────────────────────────────────────────────────────
app = FastAPI(
    title="IT Support Agent API",
    description="AI-powered IT helpdesk agent with multi-agent orchestration",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Request / Response Models ─────────────────────────────────────────────────
class ChatRequest(BaseModel):
    message: str
    session_id: Optional[str] = None
    user_id: Optional[str] = None
    user_email: Optional[str] = None


class SessionResponse(BaseModel):
    session_id: str
    case_id: Optional[str] = None
    status: str
    issue_type: Optional[str] = None
    turn_count: int = 0


class HealthResponse(BaseModel):
    status: str
    phoenix_url: Optional[str] = None
    model: str


# ── Helpers ───────────────────────────────────────────────────────────────────
def build_user_context(user_id: Optional[str], user_email: Optional[str]) -> tuple[str, Optional[dict]]:
    """Build system context string from user identity and return lookup metadata."""
    if not user_id and not user_email:
        return "", None

    from backend.tools.user_directory import lookup_user
    result = lookup_user(user_id=user_id, email=user_email)
    if not result.get("found"):
        return "", result

    user = result["user"]
    return (
        f"[EMPLOYEE CONTEXT — already confirmed, do not ask the employee to repeat this]\n"
        f"Name: {user['full_name']}\n"
        f"Email: {user['email']}\n"
        f"User ID: {user['user_id']}\n"
        f"Department: {user['department']}\n"
        f"Role: {user['role']} (Level: {user.get('level', 'N/A')})\n"
        f"Location: {user.get('location', 'Unknown')}\n"
        f"Manager: {user.get('manager_email', 'Unknown')}\n"
        f"Okta Status: {user.get('okta_status', 'UNKNOWN')}\n"
        f"Groups: {', '.join(user.get('groups', []))}\n"
        f"Probationary: {'Yes, ends ' + user.get('probation_end_date','') if user.get('probationary') else 'No'}\n\n"
        f"[Employee message follows]:\n"
    ), result


def normalize_user_context_result(value: str | tuple[str, Optional[dict]]) -> tuple[str, Optional[dict]]:
    if isinstance(value, tuple):
        context, lookup_result = value
        return context, lookup_result
    return value, None


def extract_tool_name(raw_item) -> Optional[str]:
    """Safely extract function name from a tool call raw_item."""
    try:
        # ResponseFunctionToolCall has a 'name' attribute
        return getattr(raw_item, "name", None)
    except Exception:
        return None


def extract_text_delta(event_data) -> Optional[str]:
    """Extract text delta from a raw response stream event."""
    try:
        evt_type = getattr(event_data, "type", "")
        if evt_type == "response.output_text.delta":
            return getattr(event_data, "delta", None)
    except Exception:
        pass
    return None


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def build_tool_call_id(
    raw_item,
    *,
    session_id: str,
    turn_index: int,
    sequence: int,
    tool_name: str,
) -> str:
    raw_id = getattr(raw_item, "id", None)
    if raw_id:
        return str(raw_id)
    return f"{session_id}:{turn_index}:{sequence}:{tool_name}"


def infer_issue_type(*, user_message: str, tool_name: Optional[str] = None) -> Optional[str]:
    tool_map = {
        "consult_account_agent": "account_login",
        "consult_network_agent": "vpn_network",
        "consult_permission_agent": "access_permission",
    }
    if tool_name and tool_name in tool_map:
        return tool_map[tool_name]

    text = user_message.lower()
    if any(token in text for token in ("okta", "password", "login", "log in", "mfa", "unlock")):
        return "account_login"
    if any(token in text for token in ("vpn", "network", "disconnect", "latency", "slow internal")):
        return "vpn_network"
    if any(token in text for token in ("access", "permission", "snowflake", "grafana", "jira", "github")):
        return "access_permission"
    return None


def build_trace_tags(*, issue_type: Optional[str], agent_name: str) -> list[str]:
    normalized_agent = agent_name.lower().replace(" ", "-")
    tags = ["chat", "it-support", f"agent:{normalized_agent}"]
    if issue_type:
        tags.append(f"issue:{issue_type}")
    else:
        tags.append("issue:unknown")
    return tags


def extract_visible_assistant_output(items: list[dict], fallback: str = "") -> str:
    """Return the last visible assistant message from replay items."""
    fallback = fallback.strip()

    def extract_item_text(item: dict) -> str:
        content = item.get("content", "")
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            parts = []
            for part in content:
                if isinstance(part, dict) and part.get("type") == "output_text":
                    text = part.get("text", "")
                    if isinstance(text, str) and text.strip():
                        parts.append(text.strip())
            return "\n".join(parts).strip()
        return ""

    for item in reversed(items):
        if item.get("role") == "assistant" and item.get("phase") == "final_answer":
            candidate = extract_item_text(item)
            if candidate:
                return candidate

    for item in reversed(items):
        if item.get("role") == "assistant":
            candidate = extract_item_text(item)
            if candidate:
                return candidate if len(candidate) >= len(fallback) else fallback
    return fallback


# ── Endpoints ─────────────────────────────────────────────────────────────────
@app.get("/api/health", response_model=HealthResponse)
async def health():
    return HealthResponse(
        status="ok",
        phoenix_url=getattr(app.state, "phoenix_url", None),
        model=os.getenv("OPENAI_MODEL", "gpt-4o"),
    )


@app.post("/api/chat")
async def chat(req: ChatRequest):
    """
    Main streaming chat endpoint.
    Returns a text/event-stream SSE response with typed events.
    """
    # Session management
    session_id, sdk_session = conversation_service.get_or_create_session(req.session_id)

    # Get or create case
    cases = conversation_service.get_session_cases(session_id)
    open_cases = [c for c in cases if c["status"] == "open"]
    if open_cases:
        case_id = open_cases[0]["case_id"]
    else:
        case_id = conversation_service.create_case(session_id, user_id=req.user_id)

    # Increment turn
    conversation_service.increment_case_counter(case_id, "turn_count")
    case_state = conversation_service.get_case(case_id) or {}
    turn_index = case_state.get("turn_count", 0)

    # Build the input — prepend user context on first message
    user_context, user_lookup_result = normalize_user_context_result(
        build_user_context(req.user_id, req.user_email)
    )
    user_message = req.message.strip()
    if user_context and not open_cases:
        print(f"[AGENT: context_injection] Prepending employee identity context for user: {req.user_id or req.user_email}")
        enriched_message = user_context + user_message
    else:
        enriched_message = user_message

    # Store user message in session history
    sdk_session.add_message("user", enriched_message)

    # Build runner input from replay-ready SDK items when available; otherwise fall back
    # to the legacy plain-text transcript history for old sessions.
    replay_items = conversation_service.get_session_items(session_id)
    if replay_items:
        runner_input = replay_items + [{"role": "user", "content": enriched_message}]
    else:
        runner_input = sdk_session.get_history()

    preflight_tool_events: list[dict] = []
    if user_lookup_result is not None:
        tool_name = "tool_lookup_user"
        tool_presentation = get_tool_presentation(tool_name)
        tool_call_id = f"preflight:user_lookup:{session_id}:{turn_index}"
        started_at = utc_now_iso()
        input_preview = json.dumps(
            {"user_id": req.user_id, "email": req.user_email},
            ensure_ascii=False,
        )[:200]
        summary = summarize_tool_output(tool_name, user_lookup_result)
        ended_at = utc_now_iso()
        duration_ms = max(
            0,
            int(
                (
                    datetime.fromisoformat(ended_at.replace("Z", "+00:00"))
                    - datetime.fromisoformat(started_at.replace("Z", "+00:00"))
                ).total_seconds()
                * 1000
            ),
        )

        conversation_service.create_tool_event(
            tool_call_id=tool_call_id,
            session_id=session_id,
            case_id=case_id,
            turn_index=turn_index,
            sequence=1,
            agent_name="Main Agent",
            tool_name=tool_name,
            input_preview=input_preview,
            started_at=started_at,
            kind=tool_presentation["kind"],
            display_label=tool_presentation["display_label"],
            parent_tool_call_id=None,
            scope_agent="Main Agent",
        )
        conversation_service.complete_tool_event(
            tool_call_id=tool_call_id,
            output_preview=json.dumps(user_lookup_result, ensure_ascii=False)[:300],
            ended_at=ended_at,
            duration_ms=duration_ms,
            summary_json=json.dumps(summary) if summary else None,
        )

        preflight_tool_events = [
            {
                "type": "tool_call",
                "tool_call_id": tool_call_id,
                "sequence": 1,
                "tool": tool_name,
                "agent": "Main Agent",
                "kind": tool_presentation["kind"],
                "display_label": tool_presentation["display_label"],
                "input": input_preview,
                "status": "started",
                "started_at": started_at,
                "parent_tool_call_id": None,
                "scope_agent": "Main Agent",
                "summary": None,
            },
            {
                "type": "tool_result",
                "tool_call_id": tool_call_id,
                "sequence": 1,
                "tool": tool_name,
                "agent": "Main Agent",
                "kind": tool_presentation["kind"],
                "display_label": tool_presentation["display_label"],
                "parent_tool_call_id": None,
                "scope_agent": "Main Agent",
                "output_preview": json.dumps(user_lookup_result, ensure_ascii=False)[:300],
                "ended_at": ended_at,
                "duration_ms": duration_ms,
                "status": "completed",
                "summary": summary,
            },
        ]

    agent = get_triage_agent()

    async def event_stream() -> AsyncGenerator[str, None]:
        """SSE generator."""
        open_tool_call_ids: list[str] = []
        tool_call_map: dict[str, dict] = {}
        active_handoff_stack: list[str] = []
        tool_sequence = len(preflight_tool_events) // 2
        result = None
        try:
            # Emit initial metadata
            yield f"data: {json.dumps({'type': 'session', 'session_id': session_id, 'case_id': case_id})}\n\n"
            for tool_event in preflight_tool_events:
                yield f"data: {json.dumps(tool_event)}\n\n"

            public_agent_name = agent.name
            current_agent_name = public_agent_name
            assistant_content = ""
            inferred_issue_type = case_state.get("issue_type") or infer_issue_type(user_message=user_message)
            trace_tags = build_trace_tags(issue_type=inferred_issue_type, agent_name=public_agent_name)
            trace_metadata = {
                "case_id": case_id,
                "workflow_name": TRACE_WORKFLOW_NAME,
                "channel": "sse",
                "conversation.turn": turn_index,
                "current_agent": public_agent_name,
                "issue_type": inferred_issue_type,
                "case_status": case_state.get("status", "open"),
                "history_item_count": len(replay_items),
                "has_employee_context": bool(user_context and not open_cases),
            }
            trace_context_metadata = {
                **trace_metadata,
                **build_phoenix_input_metadata(runner_input),
            }
            if inferred_issue_type and not case_state.get("issue_type"):
                conversation_service.update_case(case_id, issue_type=inferred_issue_type)
                case_state["issue_type"] = inferred_issue_type

            logger.info(f"[🧠 AGENT/LLM] Preparing to execute agent logic. Current Agent: {current_agent_name}, Session: {session_id}, Input items: {len(runner_input)}")
            logger.debug(f"[🧠 AGENT/LLM] Agent Input Payload:\n{json.dumps(runner_input, indent=2, ensure_ascii=False)}")

            # Trace the full chat request as one workflow, following the OpenAI Agents SDK pattern.
            with trace(
                workflow_name=TRACE_WORKFLOW_NAME,
                group_id=session_id,
                metadata=trace_context_metadata,
            ):
                with using_attributes(
                    session_id=session_id,
                    user_id=req.user_id or "",
                    metadata=trace_context_metadata,
                    tags=trace_tags,
                ):
                    # Run with full conversation history as input.
                    result = Runner.run_streamed(
                        starting_agent=agent,
                        input=runner_input,
                        run_config=None,
                    )

                    async for event in result.stream_events():
                        # ── Active agent updates (manager/sub-agent execution) ───
                        if isinstance(event, AgentUpdatedStreamEvent):
                            current_agent_name = event.new_agent.name
                            logger.info(f"[🔄 AGENT] Active agent updated to: {current_agent_name}")
                            if current_agent_name == public_agent_name:
                                active_handoff_stack.clear()
                            else:
                                while active_handoff_stack:
                                    top_handoff = tool_call_map.get(active_handoff_stack[-1], {})
                                    if top_handoff.get("target_agent_name") == current_agent_name:
                                        break
                                    active_handoff_stack.pop()

                        # ── Streaming tokens ──────────────────────────────────────
                        elif isinstance(event, RawResponsesStreamEvent):
                            delta = extract_text_delta(event.data)
                            if delta:
                                if current_agent_name != public_agent_name:
                                    yield f"data: {json.dumps({'type': 'thinking', 'content': delta, 'agent': current_agent_name})}\n\n"
                                    continue
                                if not assistant_content:
                                    logger.info(f"[🧠 AGENT/LLM] Agent '{current_agent_name}' started generating response tokens...")
                                assistant_content += delta
                                yield f"data: {json.dumps({'type': 'token', 'content': delta, 'agent': current_agent_name})}\n\n"

                        # ── Tool calls ─────────────────────────────────────────────
                        elif isinstance(event, RunItemStreamEvent):
                            name = event.name
                            item = event.item

                            if name == "tool_called":
                                raw = getattr(item, "raw_item", None)
                                tool_name = extract_tool_name(raw) or "unknown_tool"
                                tool_presentation = get_tool_presentation(tool_name)
                                tool_kind = tool_presentation["kind"]
                                display_label = tool_presentation["display_label"]
                                target_agent_name = tool_presentation.get("target_agent_name")
                                issue_type_from_tool = infer_issue_type(
                                    user_message=user_message,
                                    tool_name=tool_name,
                                )
                                if issue_type_from_tool and issue_type_from_tool != inferred_issue_type:
                                    inferred_issue_type = issue_type_from_tool
                                    if not case_state.get("issue_type"):
                                        conversation_service.update_case(case_id, issue_type=inferred_issue_type)
                                        case_state["issue_type"] = inferred_issue_type
                                arguments = getattr(raw, "arguments", "") if raw else ""
                                input_preview = str(arguments)[:200]
                                tool_sequence += 1
                                tool_call_id = build_tool_call_id(
                                    raw,
                                    session_id=session_id,
                                    turn_index=turn_index,
                                    sequence=tool_sequence,
                                    tool_name=tool_name,
                                )
                                started_at = utc_now_iso()
                                parent_tool_call_id = active_handoff_stack[-1] if active_handoff_stack else None
                                logger.info(
                                    f"[🛠️ TOOL] Agent '{current_agent_name}' invoked tool '{tool_name}' with arguments:\n{arguments}"
                                )

                                tool_call = {
                                    "tool_call_id": tool_call_id,
                                    "sequence": tool_sequence,
                                    "tool": tool_name,
                                    "agent": current_agent_name,
                                    "kind": tool_kind,
                                    "display_label": display_label,
                                    "input": input_preview,
                                    "status": "started",
                                    "started_at": started_at,
                                    "parent_tool_call_id": parent_tool_call_id,
                                    "scope_agent": current_agent_name,
                                    "summary": None,
                                }
                                tool_call_map[tool_call_id] = {
                                    **tool_call,
                                    "target_agent_name": target_agent_name,
                                }
                                open_tool_call_ids.append(tool_call_id)
                                if tool_kind == "agent_handoff":
                                    active_handoff_stack.append(tool_call_id)

                                conversation_service.create_tool_event(
                                    tool_call_id=tool_call_id,
                                    session_id=session_id,
                                    case_id=case_id,
                                    turn_index=turn_index,
                                    sequence=tool_sequence,
                                    agent_name=current_agent_name,
                                    tool_name=tool_name,
                                    input_preview=input_preview,
                                    started_at=started_at,
                                    kind=tool_kind,
                                    display_label=display_label,
                                    parent_tool_call_id=parent_tool_call_id,
                                    scope_agent=current_agent_name,
                                )

                                yield f"data: {json.dumps({'type': 'tool_call', **tool_call})}\n\n"

                                conversation_service.append_to_case_list(
                                    case_id,
                                    "tools_tried",
                                    {
                                        "tool": tool_name,
                                        "agent": current_agent_name,
                                        "turn_index": turn_index,
                                        "tool_call_id": tool_call_id,
                                    },
                                )
                                conversation_service.increment_case_counter(case_id, "tool_call_count")

                            elif name == "tool_output":
                                output = getattr(item, "output", "")
                                logger.info(f"[🛠️ TOOL] Tool returned output:\n{str(output)}")
                                if not open_tool_call_ids:
                                    continue

                                tool_call_id = open_tool_call_ids.pop(0)
                                tool_call = tool_call_map.get(tool_call_id, {})
                                summary = summarize_tool_output(tool_call.get("tool", ""), output)
                                ended_at = utc_now_iso()
                                started_at = tool_call.get("started_at", ended_at)
                                duration_ms = max(
                                    0,
                                    int(
                                        (
                                            datetime.fromisoformat(ended_at.replace("Z", "+00:00"))
                                            - datetime.fromisoformat(started_at.replace("Z", "+00:00"))
                                        ).total_seconds()
                                        * 1000
                                    ),
                                )
                                persisted_tool_event = conversation_service.complete_tool_event(
                                    tool_call_id=tool_call_id,
                                    output_preview=str(output)[:300],
                                    ended_at=ended_at,
                                    duration_ms=duration_ms,
                                    summary_json=json.dumps(summary) if summary else None,
                                ) or {}
                                yield f"data: {json.dumps({'type': 'tool_result', 'tool_call_id': tool_call_id, 'sequence': tool_call.get('sequence'), 'tool': tool_call.get('tool'), 'agent': tool_call.get('agent'), 'kind': tool_call.get('kind'), 'display_label': tool_call.get('display_label'), 'parent_tool_call_id': tool_call.get('parent_tool_call_id'), 'scope_agent': tool_call.get('scope_agent'), 'output_preview': str(output)[:300], 'ended_at': ended_at, 'duration_ms': duration_ms, 'status': persisted_tool_event.get('status', 'completed'), 'summary': summary})}\n\n"

                                # ── Emit dedicated escalation event when handoff is created ─────
                                if tool_call.get("tool") == "tool_execute_action":
                                    try:
                                        raw_output = json.loads(output) if isinstance(output, str) else output
                                        # The action executor wraps result under "result" key on success
                                        action_result = raw_output.get("result", raw_output)
                                        if action_result.get("handoff_id"):
                                            handoff = action_result
                                            escalation_event = {
                                                "type": "escalation",
                                                "handoff_id": handoff.get("handoff_id"),
                                                "assigned_queue": handoff.get("assigned_queue"),
                                                "urgency": handoff.get("urgency", "medium"),
                                                "user_summary": handoff.get("user_summary", ""),
                                                "user_profile": handoff.get("user_profile", {}),
                                                "conversation_summary": handoff.get("conversation_summary", []),
                                                "tools_used": handoff.get("tools_used", []),
                                                "findings": handoff.get("findings", []),
                                                "actions_attempted": handoff.get("actions_attempted", []),
                                                "why_escalated": handoff.get("why_escalated", ""),
                                                "recommended_next_steps_for_human": handoff.get("recommended_next_steps_for_human", []),
                                                "created_at": handoff.get("created_at"),
                                            }
                                            logger.info(f"[🚨 ESCALATION] Handoff created: {handoff.get('handoff_id')}")
                                            yield f"data: {json.dumps(escalation_event)}\n\n"
                                    except Exception as esc_err:
                                        logger.warning(f"[⚠️ ESCALATION] Could not parse handoff output: {esc_err}")

                if result is not None:
                    assistant_content = extract_visible_assistant_output(
                        result.to_input_list(),
                        fallback=assistant_content,
                    )
                    set_phoenix_output_metadata(trace_context_metadata, assistant_content)

            # ── Output guardrail (streaming) ──────────────────────────────────
            # Only run when there is actual content to check — skip empty
            # responses (tool-only turns) to avoid spurious empty_output blocks.
            if assistant_content:
                output_gr = guardrails_service.check_output(assistant_content)
                if output_gr.action == "block":
                    logger.warning(
                        "[guardrail:output] Post-stream block — reason=%s session=%s",
                        output_gr.reason,
                        session_id,
                    )
                    yield f"data: {json.dumps({'type': 'guardrail', 'stage': 'output', 'action': 'block', 'reason': output_gr.reason, 'message': output_gr.content})}\n\n"
                    yield f"data: {json.dumps({'type': 'done', 'agent': public_agent_name, 'session_id': session_id, 'case_id': case_id})}\n\n"
                    return
                if output_gr.action == "redact":
                    logger.info(
                        "[guardrail:output] Post-stream redact — reason=%s session=%s",
                        output_gr.reason,
                        session_id,
                    )
                    yield f"data: {json.dumps({'type': 'guardrail', 'stage': 'output', 'action': 'redact', 'reason': output_gr.reason, 'message': output_gr.content})}\n\n"
                    # Use the safe version for storage so the redacted text
                    # is what gets persisted in session history, not the original.
                    assistant_content = output_gr.content

            # Persist assistant response to session history
            if assistant_content:
                logger.info(f"[🧠 AGENT/LLM] Agent Output Response:\n{assistant_content}")
                sdk_session.add_message("assistant", assistant_content)

            if result is not None:
                conversation_service.replace_session_items(session_id, result.to_input_list())
            conversation_service.update_case(
                case_id,
                current_agent_name=public_agent_name,
            )

            yield f"data: {json.dumps({'type': 'done', 'agent': public_agent_name, 'session_id': session_id, 'case_id': case_id})}\n\n"

        except InputGuardrailTripwireTriggered as e:
            gr = e.guardrail_result.output.output_info
            logger.warning(
                "[guardrail:input] Tripwire triggered — reason=%s session=%s",
                gr.reason,
                session_id,
            )
            yield f"data: {json.dumps({'type': 'guardrail', 'stage': 'input', 'action': 'block', 'reason': gr.reason, 'message': gr.content})}\n\n"
            yield f"data: {json.dumps({'type': 'done', 'agent': agent.name, 'session_id': session_id, 'case_id': case_id})}\n\n"

        except OutputGuardrailTripwireTriggered as e:
            gr = e.guardrail_result.output.output_info
            logger.warning(
                "[guardrail:output] Tripwire triggered — reason=%s session=%s",
                gr.reason,
                session_id,
            )
            yield f"data: {json.dumps({'type': 'guardrail', 'stage': 'output', 'action': 'block', 'reason': gr.reason, 'message': gr.content})}\n\n"
            yield f"data: {json.dumps({'type': 'done', 'agent': agent.name, 'session_id': session_id, 'case_id': case_id})}\n\n"

        except Exception as e:
            for tool_call_id in list(open_tool_call_ids):
                tool_call = tool_call_map.get(tool_call_id, {})
                ended_at = utc_now_iso()
                started_at = tool_call.get("started_at", ended_at)
                duration_ms = max(
                    0,
                    int(
                        (
                            datetime.fromisoformat(ended_at.replace("Z", "+00:00"))
                            - datetime.fromisoformat(started_at.replace("Z", "+00:00"))
                        ).total_seconds()
                        * 1000
                    ),
                )
                conversation_service.complete_tool_event(
                    tool_call_id=tool_call_id,
                    output_preview="",
                    ended_at=ended_at,
                    duration_ms=duration_ms,
                    status="error",
                    error_text=str(e),
                    summary_json=None,
                )
            logger.exception(f"Error in chat stream: {e}")
            yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.get("/api/session/{session_id}", response_model=SessionResponse)
async def get_session(session_id: str):
    cases = conversation_service.get_session_cases(session_id)
    if not cases:
        raise HTTPException(status_code=404, detail="Session not found")
    case = cases[0]
    return SessionResponse(
        session_id=session_id,
        case_id=case["case_id"],
        status=case["status"],
        issue_type=case.get("issue_type"),
        turn_count=case.get("turn_count", 0),
    )


@app.get("/api/session/{session_id}/timeline")
async def get_session_timeline(session_id: str):
    return {
        "session_id": session_id,
        "tool_events": conversation_service.get_tool_events(session_id),
    }


@app.get("/api/users")
async def list_users():
    """Return mock users for the demo user selector."""
    from backend.db.database import get_connection
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT user_id, email, full_name, department, role, level,
                   location, office, okta_status, probationary
            FROM users
            ORDER BY department, full_name
        """)
        return {"users": [dict(r) for r in cur.fetchall()]}
    finally:
        conn.close()


@app.get("/api/cases/{case_id}")
async def get_case(case_id: str):
    case = conversation_service.get_case(case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    return case


@app.get("/api/phoenix-url")
async def get_phoenix_url():
    return {"phoenix_url": getattr(app.state, "phoenix_url", None)}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "backend.main:app",
        host="0.0.0.0",
        port=int(os.getenv("BACKEND_PORT", 8000)),
        reload=True,
    )
