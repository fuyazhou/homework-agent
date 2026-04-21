"""
Conversation Service — manages session state, case state, and message history.

This application uses app-managed local replay for conversation continuity.
We persist a plain-text transcript for UI/audit purposes and separately persist
the SDK's replay-ready input items so future turns can resume tools, handoffs,
and other structured state without relying on raw text history alone.
"""

import json
import uuid
from datetime import UTC, datetime
from typing import Any, Optional
from pathlib import Path

from backend.db.database import get_connection

DB_PATH = str(Path(__file__).parent.parent.parent / "data" / "it_support.db")


class SimpleSQLiteSession:
    """
    Lightweight SQLite-backed conversation history session.
    Stores plain-text transcript rows for UI display and auditing.
    """

    def __init__(self, session_id: str):
        self.session_id = session_id
        self._ensure_table()

    def _ensure_table(self):
        conn = get_connection()
        try:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS session_messages (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id  TEXT NOT NULL,
                    role        TEXT NOT NULL,
                    content     TEXT NOT NULL,
                    created_at  TEXT DEFAULT (datetime('now'))
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_session_messages ON session_messages(session_id)")
            conn.commit()
        finally:
            conn.close()

    def add_message(self, role: str, content: str):
        conn = get_connection()
        try:
            conn.execute(
                "INSERT INTO session_messages (session_id, role, content) VALUES (?,?,?)",
                (self.session_id, role, content)
            )
            conn.commit()
        finally:
            conn.close()

    def get_history(self) -> list[dict]:
        """Return full conversation history as list of {role, content} dicts."""
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT role, content FROM session_messages WHERE session_id = ? ORDER BY id",
                (self.session_id,)
            )
            return [{"role": r["role"], "content": r["content"]} for r in cur.fetchall()]
        finally:
            conn.close()

    def build_input(self, new_message: str) -> list[dict]:
        """Build full input list: history + new user message."""
        history = self.get_history()
        history.append({"role": "user", "content": new_message})
        return history


def _to_jsonable(value: Any) -> Any:
    """Recursively convert SDK input items into JSON-serializable structures."""
    if isinstance(value, dict):
        return {k: _to_jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_to_jsonable(item) for item in value]
    if isinstance(value, tuple):
        return [_to_jsonable(item) for item in value]
    if hasattr(value, "model_dump"):
        return _to_jsonable(value.model_dump(mode="json"))
    return value


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


class ConversationService:
    """
    Manages three layers of memory:
    1. Transcript memory: SimpleSQLiteSession (plain-text transcript per session)
    2. Replay memory: SDK replay-ready input items per session
    2. Case memory: structured CaseState stored in SQLite cases table
    3. Long-term: resolution_history (shared, preloaded, searchable via FTS5)
    """

    def get_or_create_session(self, session_id: Optional[str] = None) -> tuple[str, SimpleSQLiteSession]:
        """Get or create a session."""
        if not session_id:
            session_id = f"sess_{uuid.uuid4().hex[:12]}"
        session = SimpleSQLiteSession(session_id=session_id)
        return session_id, session

    def create_case(self, session_id: str, user_id: Optional[str] = None) -> str:
        """Create a new structured case record."""
        case_id = f"case_{uuid.uuid4().hex[:8]}"
        conn = get_connection()
        try:
            conn.execute("""
                INSERT INTO cases (case_id, session_id, user_id)
                VALUES (?, ?, ?)
            """, (case_id, session_id, user_id))
            conn.commit()
        finally:
            conn.close()
        return case_id

    def get_session_items(self, session_id: str) -> list[dict]:
        """Return replay-ready SDK input items for the session, if present."""
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT item_json FROM session_items WHERE session_id = ? ORDER BY seq",
                (session_id,),
            )
            return [json.loads(row["item_json"]) for row in cur.fetchall()]
        finally:
            conn.close()

    def replace_session_items(self, session_id: str, items: list[dict]) -> None:
        """Replace the replay-ready SDK input items stored for a session."""
        conn = get_connection()
        try:
            conn.execute("DELETE FROM session_items WHERE session_id = ?", (session_id,))
            conn.executemany(
                """
                INSERT INTO session_items (session_id, seq, item_json)
                VALUES (?, ?, ?)
                """,
                [
                    (session_id, idx, json.dumps(_to_jsonable(item)))
                    for idx, item in enumerate(items)
                ],
            )
            conn.commit()
        finally:
            conn.close()

    def get_case(self, case_id: str) -> Optional[dict]:
        """Retrieve case state."""
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT * FROM cases WHERE case_id = ?", (case_id,))
            row = cur.fetchone()
            if not row:
                return None
            case = dict(row)
            for field in ("hypotheses", "tools_tried", "findings", "actions_taken"):
                case[field] = json.loads(case.get(field) or "[]")
            case["slots"] = json.loads(case.get("slots") or "{}")
            return case
        finally:
            conn.close()

    def update_case(self, case_id: str, **updates) -> None:
        """Update structured case fields."""
        conn = get_connection()
        try:
            for field in ("slots", "hypotheses", "tools_tried", "findings", "actions_taken", "handoff_package"):
                if field in updates and isinstance(updates[field], (dict, list)):
                    updates[field] = json.dumps(updates[field])
            updates["updated_at"] = _utc_now_iso()
            set_clause = ", ".join(f"{k} = ?" for k in updates)
            values = list(updates.values()) + [case_id]
            conn.execute(f"UPDATE cases SET {set_clause} WHERE case_id = ?", values)
            conn.commit()
        finally:
            conn.close()

    def append_to_case_list(self, case_id: str, field: str, item: dict) -> None:
        """Append an item to a JSON list field in the case."""
        case = self.get_case(case_id)
        if not case:
            return
        current = case.get(field, [])
        if isinstance(current, str):
            current = json.loads(current)
        current.append(item)
        self.update_case(case_id, **{field: current})

    def increment_case_counter(self, case_id: str, field: str, by: int = 1) -> None:
        """Increment a numeric counter field."""
        conn = get_connection()
        try:
            conn.execute(f"UPDATE cases SET {field} = {field} + ? WHERE case_id = ?", (by, case_id))
            conn.commit()
        finally:
            conn.close()

    def get_session_cases(self, session_id: str) -> list[dict]:
        """Get all cases for a session ordered by most recent."""
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT * FROM cases WHERE session_id = ? ORDER BY created_at DESC",
                (session_id,)
            )
            return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()

    def close_case(self, case_id: str, status: str = "resolved") -> None:
        self.update_case(case_id, status=status)

    def create_tool_event(
        self,
        *,
        tool_call_id: str,
        session_id: str,
        case_id: str,
        turn_index: int,
        sequence: int,
        agent_name: str,
        tool_name: str,
        input_preview: str,
        started_at: str,
        trace_id: Optional[str] = None,
        parent_span_id: Optional[str] = None,
        tool_span_id: Optional[str] = None,
        kind: Optional[str] = None,
        display_label: Optional[str] = None,
        parent_tool_call_id: Optional[str] = None,
        scope_agent: Optional[str] = None,
        summary_json: Optional[str] = None,
    ) -> None:
        conn = get_connection()
        try:
            conn.execute(
                """
                INSERT OR REPLACE INTO tool_events (
                    tool_call_id, session_id, case_id, turn_index, sequence, agent_name,
                    tool_name, input_preview, status, started_at, trace_id, parent_span_id,
                    tool_span_id, kind, display_label, parent_tool_call_id, scope_agent,
                    summary_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'started', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tool_call_id,
                    session_id,
                    case_id,
                    turn_index,
                    sequence,
                    agent_name,
                    tool_name,
                    input_preview,
                    started_at,
                    trace_id,
                    parent_span_id,
                    tool_span_id,
                    kind,
                    display_label,
                    parent_tool_call_id,
                    scope_agent,
                    summary_json,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def complete_tool_event(
        self,
        *,
        tool_call_id: str,
        output_preview: str,
        ended_at: str,
        duration_ms: int,
        status: str = "completed",
        error_text: Optional[str] = None,
        tool_span_id: Optional[str] = None,
        summary_json: Optional[str] = None,
    ) -> Optional[dict]:
        conn = get_connection()
        try:
            conn.execute(
                """
                UPDATE tool_events
                SET output_preview = ?,
                    ended_at = ?,
                    duration_ms = ?,
                    status = ?,
                    error_text = ?,
                    tool_span_id = COALESCE(?, tool_span_id),
                    summary_json = COALESCE(?, summary_json)
                WHERE tool_call_id = ?
                """,
                (
                    output_preview,
                    ended_at,
                    duration_ms,
                    status,
                    error_text,
                    tool_span_id,
                    summary_json,
                    tool_call_id,
                ),
            )
            conn.commit()
        finally:
            conn.close()
        return self.get_tool_event(tool_call_id)

    def get_tool_event(self, tool_call_id: str) -> Optional[dict]:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT * FROM tool_events WHERE tool_call_id = ?",
                (tool_call_id,),
            )
            row = cur.fetchone()
            if not row:
                return None
            event = dict(row)
            if event.get("summary_json"):
                try:
                    event["summary"] = json.loads(event["summary_json"])
                except json.JSONDecodeError:
                    event["summary"] = None
            else:
                event["summary"] = None
            return event
        finally:
            conn.close()

    def get_tool_events(self, session_id: str) -> list[dict]:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT * FROM tool_events
                WHERE session_id = ?
                ORDER BY turn_index, sequence, id
                """,
                (session_id,),
            )
            events = []
            for row in cur.fetchall():
                event = dict(row)
                if event.get("summary_json"):
                    try:
                        event["summary"] = json.loads(event["summary_json"])
                    except json.JSONDecodeError:
                        event["summary"] = None
                else:
                    event["summary"] = None
                events.append(event)
            return events
        finally:
            conn.close()

    def build_handoff_package(self, case_id: str, why_escalated: str,
                              recommended_steps: list[str]) -> dict:
        """Build a structured escalation handoff package."""
        case = self.get_case(case_id)
        if not case:
            return {}
        return {
            "case_id": case_id,
            "session_id": case.get("session_id"),
            "user_id": case.get("user_id"),
            "issue_type": case.get("issue_type"),
            "subtype": case.get("subtype"),
            "urgency": case.get("urgency", "medium"),
            "slots": case.get("slots", {}),
            "findings": case.get("findings", []),
            "tools_used": case.get("tools_tried", []),
            "actions_attempted": case.get("actions_taken", []),
            "hypotheses_investigated": case.get("hypotheses", []),
            "why_escalated": why_escalated,
            "recommended_next_steps_for_human": recommended_steps,
            "turn_count": case.get("turn_count", 0),
            "created_at": case.get("created_at"),
            "escalated_at": _utc_now_iso(),
        }


# Singleton
conversation_service = ConversationService()
