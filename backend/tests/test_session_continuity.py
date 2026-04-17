import asyncio
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("OPENAI_API_KEY", "test-key")

from backend.db import database
from backend.main import ChatRequest, chat
from backend.services.conversation_service import conversation_service


class FakeRunResult:
    def __init__(self, replay_items, last_agent_name, events=None):
        self._replay_items = replay_items
        self._last_agent = SimpleNamespace(name=last_agent_name)
        self._events = events or []

    @property
    def last_agent(self):
        return self._last_agent

    def to_input_list(self):
        return self._replay_items

    async def stream_events(self):
        for event in self._events:
            yield event


class SessionContinuityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        self.tempdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tempdir.name) / "it_support.db"
        self.db_patch = patch.object(database, "DB_PATH", self.db_path)
        self.db_patch.start()
        database.init_db()

    def tearDown(self):
        self.db_patch.stop()
        self.tempdir.cleanup()
        super().tearDown()

    async def test_chat_reuses_persisted_session_items_and_current_agent(self):
        session_id, _ = conversation_service.get_or_create_session()
        case_id = conversation_service.create_case(session_id, user_id="u_001")

        conversation_service.update_case(case_id, current_agent_name="Account Agent")
        conversation_service.replace_session_items(
            session_id,
            [
                {"role": "user", "content": "My Okta account is locked."},
                {"role": "assistant", "content": "I can help with that."},
            ],
        )

        captured = {}
        replay_items = [
            {"role": "user", "content": "My Okta account is locked."},
            {"role": "assistant", "content": "I can help with that."},
            {"role": "user", "content": "Please unlock it."},
            {"role": "assistant", "content": "I have unlocked your account."},
        ]

        def fake_run_streamed(*, starting_agent, input, run_config):
            captured["starting_agent_name"] = starting_agent.name
            captured["input"] = input
            return FakeRunResult(replay_items=replay_items, last_agent_name="Account Agent")

        async def consume_stream(response):
            return [chunk async for chunk in response.body_iterator]

        with patch("backend.main.build_user_context", return_value=""), patch(
            "backend.main.get_triage_agent",
            return_value=SimpleNamespace(name="Triage Agent"),
        ), patch(
            "backend.main.get_agent_by_name",
            side_effect=lambda name: SimpleNamespace(name=name) if name else None,
            create=True,
        ), patch(
            "backend.main.Runner.run_streamed",
            side_effect=fake_run_streamed,
        ):
            response = await chat(ChatRequest(message="Please unlock it.", session_id=session_id))
            chunks = await consume_stream(response)

        self.assertTrue(any('"type": "session"' in chunk for chunk in chunks))
        self.assertEqual(captured["starting_agent_name"], "Account Agent")
        self.assertEqual(
            captured["input"],
            [
                {"role": "user", "content": "My Okta account is locked."},
                {"role": "assistant", "content": "I can help with that."},
                {"role": "user", "content": "Please unlock it."},
            ],
        )

        stored_items = conversation_service.get_session_items(session_id)
        self.assertEqual(stored_items, replay_items)

        case = conversation_service.get_case(case_id)
        self.assertEqual(case["current_agent_name"], "Account Agent")

    async def test_init_db_migrates_legacy_cases_schema(self):
        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.execute("DROP TABLE IF EXISTS cases")
            conn.execute(
                """
                CREATE TABLE cases (
                    case_id         TEXT PRIMARY KEY,
                    session_id      TEXT NOT NULL,
                    user_id         TEXT,
                    issue_type      TEXT,
                    subtype         TEXT,
                    urgency         TEXT DEFAULT 'medium',
                    status          TEXT DEFAULT 'open',
                    slots           TEXT DEFAULT '{}',
                    hypotheses      TEXT DEFAULT '[]',
                    tools_tried     TEXT DEFAULT '[]',
                    findings        TEXT DEFAULT '[]',
                    actions_taken   TEXT DEFAULT '[]',
                    turn_count      INTEGER DEFAULT 0,
                    tool_call_count INTEGER DEFAULT 0,
                    escalated       INTEGER DEFAULT 0,
                    handoff_package TEXT,
                    created_at      TEXT DEFAULT (datetime('now')),
                    updated_at      TEXT DEFAULT (datetime('now'))
                )
                """
            )
            conn.commit()
        finally:
            conn.close()

        database.init_db()

        conn = sqlite3.connect(str(self.db_path))
        try:
            columns = {
                row[1]
                for row in conn.execute("PRAGMA table_info(cases)").fetchall()
            }
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
        finally:
            conn.close()

        self.assertIn("current_agent_name", columns)
        self.assertIn("session_items", tables)


if __name__ == "__main__":
    unittest.main()
