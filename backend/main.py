"""
IT Support Agent — FastAPI Backend
Main entry point for the API gateway and streaming chat.

Compatible with openai-agents==0.0.13
"""

import json
import logging
import os
import uuid
from contextlib import asynccontextmanager
from typing import AsyncGenerator, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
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

# ── Disable openai.agents internal trace to api.openai.com ─────────────────
os.environ["OPENAI_AGENTS_DISABLE_TRACING"] = "true"

# ── Import agents (after env is loaded) ──────────────────────────────────────
from agents import Runner, RunConfig
from agents import RawResponsesStreamEvent, RunItemStreamEvent, AgentUpdatedStreamEvent

from backend.agents.agents import get_agent_by_name, get_triage_agent
from backend.db.database import init_db
from backend.db.seed import seed_all
from backend.services.conversation_service import conversation_service
from backend.tracing.phoenix_setup import setup_phoenix_tracing


# ── App Lifespan ──────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("🚀 Starting IT Support Agent backend...")

    # Ensure base schema and migrations run before any writes.
    init_db()

    # Seed DB (idempotent)
    seed_all()

    # Start Phoenix tracing
    phoenix_url = setup_phoenix_tracing()
    if phoenix_url:
        app.state.phoenix_url = phoenix_url
        logger.info(f"🔭 Phoenix UI: {phoenix_url}")
    else:
        app.state.phoenix_url = None

    logger.info("✅ IT Support Agent ready!")
    yield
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
def build_user_context(user_id: Optional[str], user_email: Optional[str]) -> str:
    """Build system context string from user identity."""
    if not user_id and not user_email:
        return ""

    from backend.tools.user_directory import lookup_user
    result = lookup_user(user_id=user_id, email=user_email)
    if not result.get("found"):
        return ""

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
    )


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

    # Build the input — prepend user context on first message
    user_context = build_user_context(req.user_id, req.user_email)
    user_message = req.message.strip()
    if user_context and not open_cases:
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

    current_case = conversation_service.get_case(case_id) or {}
    agent = get_agent_by_name(current_case.get("current_agent_name")) or get_triage_agent()

    async def event_stream() -> AsyncGenerator[str, None]:
        """SSE generator."""
        try:
            # Emit initial metadata
            yield f"data: {json.dumps({'type': 'session', 'session_id': session_id, 'case_id': case_id})}\n\n"

            current_agent_name = agent.name
            assistant_content = ""

            logger.info(f"[🧠 AGENT/LLM] Preparing to execute agent logic. Current Agent: {current_agent_name}, Session: {session_id}")
            logger.info(f"[🧠 AGENT/LLM] Agent Input Payload:\n{json.dumps(runner_input, indent=2, ensure_ascii=False)}")

            # Run with full conversation history as input
            result = Runner.run_streamed(
                starting_agent=agent,
                input=runner_input,
                run_config=RunConfig(
                    workflow_name="it_support_chat",
                    group_id=session_id,
                    trace_metadata={"session_id": session_id, "case_id": case_id},
                ),
            )

            async for event in result.stream_events():
                # ── Agent handoff ─────────────────────────────────────────
                if isinstance(event, AgentUpdatedStreamEvent):
                    current_agent_name = event.new_agent.name
                    logger.info(f"[🔄 HANDOFF] Transferring control to different agent: {current_agent_name}")
                    yield f"data: {json.dumps({'type': 'agent_change', 'agent': current_agent_name})}\n\n"

                # ── Streaming tokens ──────────────────────────────────────
                elif isinstance(event, RawResponsesStreamEvent):
                    delta = extract_text_delta(event.data)
                    if delta:
                        if not assistant_content:
                            logger.info(f"[🧠 AGENT/LLM] Agent '{current_agent_name}' started generating response tokens...")
                        assistant_content += delta
                        yield f"data: {json.dumps({'type': 'token', 'content': delta, 'agent': current_agent_name})}\n\n"

                # ── Tool calls and handoffs ───────────────────────────────
                elif isinstance(event, RunItemStreamEvent):
                    name = event.name
                    item = event.item

                    if name == "tool_called":
                        tool_name = extract_tool_name(getattr(item, "raw_item", None))
                        if not tool_name:
                            tool_name = "unknown_tool"
                        # Limit input preview for display
                        raw = getattr(item, "raw_item", None)
                        arguments = getattr(raw, "arguments", "") if raw else ""
                        logger.info(f"[🛠️ TOOL] Agent '{current_agent_name}' invoked tool '{tool_name}' with arguments:\n{arguments}")
                        yield f"data: {json.dumps({'type': 'tool_call', 'tool': tool_name, 'input': str(arguments)[:200], 'agent': current_agent_name})}\n\n"

                        # Track in case state
                        conversation_service.append_to_case_list(
                            case_id, "tools_tried",
                            {"tool": tool_name, "agent": current_agent_name}
                        )
                        conversation_service.increment_case_counter(case_id, "tool_call_count")

                    elif name == "tool_output":
                        output = getattr(item, "output", "")
                        logger.info(f"[🛠️ TOOL] Tool returned output:\n{str(output)}")
                        yield f"data: {json.dumps({'type': 'tool_result', 'output_preview': str(output)[:300]})}\n\n"

                    elif name in ("handoff_requested", "handoff_occured"):
                        target = getattr(item, "target_agent", None)
                        target_name = getattr(target, "name", "") if target else current_agent_name
                        logger.info(f"[🔄 HANDOFF] Handoff related event '{name}' targeting agent '{target_name}'")
                        yield f"data: {json.dumps({'type': 'handoff', 'to_agent': target_name, 'agent': current_agent_name})}\n\n"

            # Persist assistant response to session history
            if assistant_content:
                logger.info(f"[🧠 AGENT/LLM] Agent Output Response:\n{assistant_content}")
                sdk_session.add_message("assistant", assistant_content)

            conversation_service.replace_session_items(session_id, result.to_input_list())
            conversation_service.update_case(
                case_id,
                current_agent_name=result.last_agent.name,
            )

            yield f"data: {json.dumps({'type': 'done', 'agent': current_agent_name, 'session_id': session_id, 'case_id': case_id})}\n\n"

        except Exception as e:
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
