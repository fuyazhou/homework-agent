import asyncio
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("OPENAI_API_KEY", "test-key")

from backend.db import database
from backend.agents.agents import get_agent_by_name
from backend.main import APP_TRACE_NAME, ChatRequest, chat, extract_visible_assistant_output
from backend.services.conversation_service import conversation_service
from openinference.semconv.trace import OpenInferenceSpanKindValues, SpanAttributes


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


class FakeAgentUpdatedStreamEvent:
    def __init__(self, agent_name):
        self.new_agent = SimpleNamespace(name=agent_name)


class FakeRawResponsesStreamEvent:
    def __init__(self, delta):
        self.data = SimpleNamespace(type="response.output_text.delta", delta=delta)


class FakeRunItemStreamEvent:
    def __init__(self, name, item):
        self.name = name
        self.item = item


class FakeSpanContext:
    def __init__(self, trace_id, span_id):
        self.trace_id = trace_id
        self.span_id = span_id


class FakeSpan:
    def __init__(self, name, trace_id, span_id):
        self.name = name
        self.attributes = {}
        self.status = None
        self.ended = False
        self._context = FakeSpanContext(trace_id=trace_id, span_id=span_id)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def set_attribute(self, key, value):
        self.attributes[key] = value

    def set_status(self, status):
        self.status = status

    def get_span_context(self):
        return self._context

    def end(self):
        self.ended = True


class FakeTracer:
    def __init__(self):
        self.spans = []
        self._trace_id = 0x1234
        self._next_span_id = 1

    def start_as_current_span(self, name):
        span = FakeSpan(name=name, trace_id=self._trace_id, span_id=self._next_span_id)
        self._next_span_id += 1
        self.spans.append(span)
        return span

    def start_span(self, name, *args, **kwargs):
        span = FakeSpan(name=name, trace_id=self._trace_id, span_id=self._next_span_id)
        self._next_span_id += 1
        self.spans.append(span)
        return span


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
            return_value=SimpleNamespace(name="Main Agent"),
        ), patch(
            "backend.main.Runner.run_streamed",
            side_effect=fake_run_streamed,
        ):
            response = await chat(ChatRequest(message="Please unlock it.", session_id=session_id))
            chunks = await consume_stream(response)

        self.assertTrue(any('"type": "session"' in chunk for chunk in chunks))
        self.assertEqual(captured["starting_agent_name"], "Main Agent")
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
        self.assertEqual(case["current_agent_name"], "Main Agent")

    async def test_chat_keeps_specialist_tokens_internal_and_persists_main_agent(self):
        session_id, _ = conversation_service.get_or_create_session()
        case_id = conversation_service.create_case(session_id, user_id="u_001")

        replay_items = [
            {"role": "user", "content": "I reset my password but still can't log in."},
            {"role": "assistant", "content": "I checked with our account specialist."},
        ]
        events = [
            FakeRawResponsesStreamEvent("I checked with our account specialist. "),
            FakeAgentUpdatedStreamEvent("Account Agent"),
            FakeRunItemStreamEvent(
                "tool_called",
                SimpleNamespace(
                    raw_item=SimpleNamespace(name="consult_account_agent", arguments='{"issue":"okta"}')
                ),
            ),
            FakeRawResponsesStreamEvent("Specialist-only troubleshooting details."),
            FakeAgentUpdatedStreamEvent("Main Agent"),
            FakeRawResponsesStreamEvent("Please try an incognito window and confirm whether MFA arrives."),
        ]

        def fake_run_streamed(*, starting_agent, input, run_config):
            return FakeRunResult(
                replay_items=replay_items,
                last_agent_name="Account Agent",
                events=events,
            )

        async def consume_stream(response):
            return [chunk async for chunk in response.body_iterator]

        with patch("backend.main.build_user_context", return_value=""), patch(
            "backend.main.Runner.run_streamed",
            side_effect=fake_run_streamed,
        ), patch(
            "backend.main.AgentUpdatedStreamEvent",
            FakeAgentUpdatedStreamEvent,
        ), patch(
            "backend.main.RawResponsesStreamEvent",
            FakeRawResponsesStreamEvent,
        ), patch(
            "backend.main.RunItemStreamEvent",
            FakeRunItemStreamEvent,
        ):
            response = await chat(ChatRequest(message="I reset my password but still can't log in.", session_id=session_id))
            chunks = await consume_stream(response)

        payloads = [
            json.loads(chunk[len("data: "):].strip())
            for chunk in chunks
            if chunk.startswith("data: ")
        ]
        token_payloads = [payload for payload in payloads if payload.get("type") == "token"]
        agent_change_payloads = [payload for payload in payloads if payload.get("type") == "agent_change"]
        tool_payloads = [payload for payload in payloads if payload.get("type") == "tool_call"]

        self.assertEqual(
            "".join(payload["content"] for payload in token_payloads),
            "I checked with our account specialist. Please try an incognito window and confirm whether MFA arrives.",
        )
        self.assertEqual(agent_change_payloads, [])
        self.assertEqual(tool_payloads[0]["agent"], "Account Agent")

        case = conversation_service.get_case(case_id)
        self.assertEqual(case["current_agent_name"], "Main Agent")

    async def test_chat_hides_internal_escalation_tokens_and_keeps_main_visible(self):
        session_id, _ = conversation_service.get_or_create_session()
        case_id = conversation_service.create_case(session_id, user_id="u_001")

        replay_items = [
            {"role": "user", "content": "I got a new phone and MFA push is not working."},
            {"role": "assistant", "content": "I reviewed this with our account specialist."},
        ]
        events = [
            FakeRawResponsesStreamEvent("I reviewed this with our account specialist. "),
            FakeAgentUpdatedStreamEvent("Account Agent"),
            FakeRunItemStreamEvent(
                "tool_called",
                SimpleNamespace(
                    raw_item=SimpleNamespace(name="consult_account_agent", arguments='{"issue":"mfa"}')
                ),
            ),
            FakeRawResponsesStreamEvent("Internal account specialist escalation summary."),
            FakeAgentUpdatedStreamEvent("Escalation Agent"),
            FakeRunItemStreamEvent(
                "tool_called",
                SimpleNamespace(
                    raw_item=SimpleNamespace(name="consult_escalation_agent", arguments='{"issue":"mfa"}')
                ),
            ),
            FakeRawResponsesStreamEvent("Escalation-only ticket creation details."),
            FakeAgentUpdatedStreamEvent("Main Agent"),
            FakeRawResponsesStreamEvent("I've created an identity-team escalation and you'll receive follow-up shortly."),
        ]

        def fake_run_streamed(*, starting_agent, input, run_config):
            return FakeRunResult(
                replay_items=replay_items,
                last_agent_name="Escalation Agent",
                events=events,
            )

        async def consume_stream(response):
            return [chunk async for chunk in response.body_iterator]

        with patch("backend.main.build_user_context", return_value=""), patch(
            "backend.main.Runner.run_streamed",
            side_effect=fake_run_streamed,
        ), patch(
            "backend.main.AgentUpdatedStreamEvent",
            FakeAgentUpdatedStreamEvent,
        ), patch(
            "backend.main.RawResponsesStreamEvent",
            FakeRawResponsesStreamEvent,
        ), patch(
            "backend.main.RunItemStreamEvent",
            FakeRunItemStreamEvent,
        ):
            response = await chat(ChatRequest(message="I got a new phone and MFA push is not working.", session_id=session_id))
            chunks = await consume_stream(response)

        payloads = [
            json.loads(chunk[len("data: "):].strip())
            for chunk in chunks
            if chunk.startswith("data: ")
        ]
        token_payloads = [payload for payload in payloads if payload.get("type") == "token"]
        agent_change_payloads = [payload for payload in payloads if payload.get("type") == "agent_change"]
        tool_payloads = [payload for payload in payloads if payload.get("type") == "tool_call"]

        self.assertEqual(
            "".join(payload["content"] for payload in token_payloads),
            "I reviewed this with our account specialist. I've created an identity-team escalation and you'll receive follow-up shortly.",
        )
        self.assertEqual(agent_change_payloads, [])
        self.assertEqual(
            [payload["agent"] for payload in tool_payloads],
            ["Account Agent", "Escalation Agent"],
        )

        case = conversation_service.get_case(case_id)
        self.assertEqual(case["current_agent_name"], "Main Agent")

    async def test_chat_emits_tool_timeline_events_and_persists_them(self):
        fake_tracer = FakeTracer()
        session_id, _ = conversation_service.get_or_create_session()
        case_id = conversation_service.create_case(session_id, user_id="u_001")

        replay_items = [
            {"role": "user", "content": "Unlock my Okta account."},
            {"role": "assistant", "content": "I checked your account."},
        ]
        tool_call = SimpleNamespace(
            id="call_lookup_user_1",
            name="tool_lookup_user",
            arguments='{"user_id":"u_001"}',
        )
        events = [
            FakeRunItemStreamEvent(
                "tool_called",
                SimpleNamespace(raw_item=tool_call),
            ),
            FakeRunItemStreamEvent(
                "tool_output",
                SimpleNamespace(output='{"found": true, "user_id": "u_001"}'),
            ),
        ]

        def fake_run_streamed(*, starting_agent, input, run_config):
            return FakeRunResult(
                replay_items=replay_items,
                last_agent_name="Main Agent",
                events=events,
            )

        async def consume_stream(response):
            return [chunk async for chunk in response.body_iterator]

        with patch("backend.main.OTEL_TRACER", fake_tracer), patch(
            "backend.main.build_user_context", return_value=""
        ), patch(
            "backend.main.Runner.run_streamed",
            side_effect=fake_run_streamed,
        ), patch(
            "backend.main.RunItemStreamEvent",
            FakeRunItemStreamEvent,
        ):
            response = await chat(ChatRequest(message="Unlock my Okta account.", session_id=session_id))
            chunks = await consume_stream(response)

        payloads = [
            json.loads(chunk[len("data: "):].strip())
            for chunk in chunks
            if chunk.startswith("data: ")
        ]
        tool_call_payload = next(payload for payload in payloads if payload.get("type") == "tool_call")
        tool_result_payload = next(payload for payload in payloads if payload.get("type") == "tool_result")

        self.assertEqual(tool_call_payload["tool_call_id"], "call_lookup_user_1")
        self.assertEqual(tool_call_payload["status"], "started")
        self.assertEqual(tool_call_payload["tool"], "tool_lookup_user")
        self.assertEqual(tool_call_payload["agent"], "Main Agent")
        self.assertEqual(tool_call_payload["sequence"], 1)
        self.assertIn("started_at", tool_call_payload)

        self.assertEqual(tool_result_payload["tool_call_id"], "call_lookup_user_1")
        self.assertEqual(tool_result_payload["status"], "completed")
        self.assertEqual(tool_result_payload["tool"], "tool_lookup_user")
        self.assertEqual(tool_result_payload["agent"], "Main Agent")
        self.assertEqual(tool_result_payload["sequence"], 1)
        self.assertIsInstance(tool_result_payload["duration_ms"], int)
        self.assertGreaterEqual(tool_result_payload["duration_ms"], 0)
        self.assertIn("ended_at", tool_result_payload)

        tool_events = conversation_service.get_tool_events(session_id)
        self.assertEqual(len(tool_events), 1)
        self.assertEqual(tool_events[0]["case_id"], case_id)
        self.assertEqual(tool_events[0]["tool_call_id"], "call_lookup_user_1")
        self.assertEqual(tool_events[0]["tool_name"], "tool_lookup_user")
        self.assertEqual(tool_events[0]["status"], "completed")
        self.assertIsInstance(tool_events[0]["duration_ms"], int)
        self.assertGreaterEqual(tool_events[0]["duration_ms"], 0)
        self.assertIn("found", tool_events[0]["output_preview"])
        self.assertEqual(tool_events[0]["tool_span_id"], format(2, "016x"))

        tool_span = next(span for span in fake_tracer.spans if span.name == "tool_lookup_user")
        self.assertEqual(
            tool_span.attributes[SpanAttributes.OPENINFERENCE_SPAN_KIND],
            OpenInferenceSpanKindValues.TOOL.value,
        )
        self.assertEqual(tool_span.attributes[SpanAttributes.TOOL_NAME], "tool_lookup_user")
        self.assertEqual(tool_span.attributes[SpanAttributes.TOOL_ID], "call_lookup_user_1")
        self.assertEqual(tool_span.attributes[SpanAttributes.INPUT_VALUE], '{"user_id":"u_001"}')
        self.assertIn("found", tool_span.attributes[SpanAttributes.OUTPUT_VALUE])
        self.assertTrue(tool_span.ended)

    async def test_chat_emits_tool_hierarchy_and_summary_metadata(self):
        fake_tracer = FakeTracer()
        session_id, _ = conversation_service.get_or_create_session()
        case_id = conversation_service.create_case(session_id, user_id="u_001")

        replay_items = [
            {"role": "user", "content": "I reset my password but still can't log in."},
            {"role": "assistant", "content": "I checked with our account specialist."},
        ]
        consult_tool = SimpleNamespace(
            id="call_consult_account_1",
            name="consult_account_agent",
            arguments='{"issue":"password"}',
        )
        search_tool = SimpleNamespace(
            id="call_search_kb_1",
            name="tool_search_kb",
            arguments='{"query":"okta password reset","issue_type":"account_login"}',
        )
        events = [
            FakeAgentUpdatedStreamEvent("Account Agent"),
            FakeRunItemStreamEvent(
                "tool_called",
                SimpleNamespace(raw_item=consult_tool),
            ),
            FakeRunItemStreamEvent(
                "tool_output",
                SimpleNamespace(output='{"status":"delegated"}'),
            ),
            FakeRunItemStreamEvent(
                "tool_called",
                SimpleNamespace(raw_item=search_tool),
            ),
            FakeRunItemStreamEvent(
                "tool_output",
                SimpleNamespace(
                    output=json.dumps(
                        {
                            "query": "okta password reset",
                            "articles_found": 1,
                            "articles": [
                                {
                                    "article_id": "okta_password_reset",
                                    "title": "Okta Password Reset",
                                    "relevant_excerpt": "Use the self-service password reset flow.",
                                }
                            ],
                            "source": "sqlite_kb_hybrid_search",
                        }
                    )
                ),
            ),
        ]

        def fake_run_streamed(*, starting_agent, input, run_config):
            return FakeRunResult(
                replay_items=replay_items,
                last_agent_name="Main Agent",
                events=events,
            )

        async def consume_stream(response):
            return [chunk async for chunk in response.body_iterator]

        with patch("backend.main.OTEL_TRACER", fake_tracer), patch(
            "backend.main.build_user_context", return_value=""
        ), patch(
            "backend.main.Runner.run_streamed",
            side_effect=fake_run_streamed,
        ), patch(
            "backend.main.AgentUpdatedStreamEvent",
            FakeAgentUpdatedStreamEvent,
        ), patch(
            "backend.main.RunItemStreamEvent",
            FakeRunItemStreamEvent,
        ):
            response = await chat(ChatRequest(message="I reset my password but still can't log in.", session_id=session_id))
            chunks = await consume_stream(response)

        payloads = [
            json.loads(chunk[len("data: "):].strip())
            for chunk in chunks
            if chunk.startswith("data: ")
        ]
        tool_call_payloads = [payload for payload in payloads if payload.get("type") == "tool_call"]
        tool_result_payloads = [payload for payload in payloads if payload.get("type") == "tool_result"]

        self.assertEqual(tool_call_payloads[0]["kind"], "agent_handoff")
        self.assertEqual(tool_call_payloads[0]["display_label"], "Account Specialist")
        self.assertIsNone(tool_call_payloads[0]["parent_tool_call_id"])

        self.assertEqual(tool_call_payloads[1]["kind"], "knowledge_search")
        self.assertEqual(tool_call_payloads[1]["parent_tool_call_id"], "call_consult_account_1")
        self.assertEqual(tool_call_payloads[1]["scope_agent"], "Account Agent")

        kb_result_payload = next(
            payload for payload in tool_result_payloads if payload["tool_call_id"] == "call_search_kb_1"
        )
        self.assertEqual(
            kb_result_payload["summary"],
            {
                "headline": "1 knowledge base article found",
                "items": ["Okta Password Reset"],
                "meta": {"query": "okta password reset", "source": "sqlite_kb_hybrid_search"},
            },
        )

        tool_events = conversation_service.get_tool_events(session_id)
        self.assertEqual(len(tool_events), 2)
        self.assertEqual(tool_events[0]["kind"], "agent_handoff")
        self.assertEqual(tool_events[1]["kind"], "knowledge_search")
        self.assertEqual(tool_events[1]["parent_tool_call_id"], "call_consult_account_1")
        self.assertEqual(
            json.loads(tool_events[1]["summary_json"]),
            {
                "headline": "1 knowledge base article found",
                "items": ["Okta Password Reset"],
                "meta": {"query": "okta password reset", "source": "sqlite_kb_hybrid_search"},
            },
        )

        search_span = next(span for span in fake_tracer.spans if span.name == "tool_search_kb")
        self.assertEqual(search_span.attributes["tool.kind"], "knowledge_search")
        self.assertEqual(search_span.attributes["tool.parent_call_id"], "call_consult_account_1")

    async def test_chat_emits_preflight_lookup_user_tool_events_for_employee_context(self):
        session_id, _ = conversation_service.get_or_create_session()

        def fake_run_streamed(*, starting_agent, input, run_config):
            return FakeRunResult(
                replay_items=input + [{"role": "assistant", "content": "I can help."}],
                last_agent_name="Main Agent",
                events=[FakeRawResponsesStreamEvent("I can help.")],
            )

        async def consume_stream(response):
            return [chunk async for chunk in response.body_iterator]

        with patch(
            "backend.main.build_user_context",
            return_value=(
                "[EMPLOYEE CONTEXT]\nName: Alice Chen\n\n[Employee message follows]:\n",
                {
                    "found": True,
                    "user": {
                        "full_name": "Alice Chen",
                        "department": "data_engineering",
                        "location": "Chicago",
                        "okta_status": "ACTIVE",
                    },
                    "source": "user_directory",
                },
            ),
        ), patch(
            "backend.main.Runner.run_streamed",
            side_effect=fake_run_streamed,
        ), patch(
            "backend.main.RawResponsesStreamEvent",
            FakeRawResponsesStreamEvent,
        ):
            response = await chat(ChatRequest(message="Help me log in.", session_id=session_id, user_id="u_001"))
            chunks = await consume_stream(response)

        payloads = [
            json.loads(chunk[len("data: "):].strip())
            for chunk in chunks
            if chunk.startswith("data: ")
        ]
        tool_call_payload = next(
            payload
            for payload in payloads
            if payload.get("type") == "tool_call"
            and str(payload.get("tool_call_id", "")).startswith("preflight:user_lookup:")
        )
        self.assertEqual(tool_call_payload["tool"], "tool_lookup_user")
        self.assertEqual(tool_call_payload["kind"], "user_lookup")
        self.assertEqual(tool_call_payload["agent"], "Main Agent")

        tool_result_payload = next(
            payload
            for payload in payloads
            if payload.get("type") == "tool_result"
            and payload.get("tool") == "tool_lookup_user"
        )
        self.assertEqual(tool_result_payload["tool"], "tool_lookup_user")
        self.assertEqual(
            tool_result_payload["summary"],
            {
                "headline": "User found",
                "items": ["Alice Chen", "data_engineering", "Chicago"],
                "meta": {"source": "user_directory", "found": True},
            },
        )

        tool_events = conversation_service.get_tool_events(session_id)
        self.assertEqual(len(tool_events), 1)
        self.assertEqual(tool_events[0]["tool_name"], "tool_lookup_user")
        self.assertEqual(tool_events[0]["kind"], "user_lookup")

    async def test_chat_creates_single_agent_root_span_with_user_visible_io(self):
        fake_tracer = FakeTracer()
        session_id, _ = conversation_service.get_or_create_session()
        req = ChatRequest(
            message="Reset my password.",
            session_id=session_id,
            user_id="u_001",
        )

        def fake_run_streamed(*, starting_agent, input, run_config):
            return FakeRunResult(
                replay_items=input + [{"role": "assistant", "content": "Password reset instructions sent."}],
                last_agent_name="Main Agent",
                events=[FakeRawResponsesStreamEvent("Password reset instructions sent.")],
            )

        async def consume_stream(response):
            return [chunk async for chunk in response.body_iterator]

        with patch("backend.main.OTEL_TRACER", fake_tracer), patch(
            "backend.main.build_user_context",
            return_value="[EMPLOYEE CONTEXT]\\nRole: Engineer\\n\\n[Employee message follows]:\\n",
        ), patch(
            "backend.main.Runner.run_streamed",
            side_effect=fake_run_streamed,
        ), patch(
            "backend.main.RawResponsesStreamEvent",
            FakeRawResponsesStreamEvent,
        ):
            response = await chat(req)
            await consume_stream(response)

        self.assertEqual([span.name for span in fake_tracer.spans], [APP_TRACE_NAME])

        agent_span = fake_tracer.spans[0]

        self.assertEqual(
            agent_span.attributes[SpanAttributes.OPENINFERENCE_SPAN_KIND],
            OpenInferenceSpanKindValues.AGENT.value,
        )
        self.assertEqual(agent_span.attributes[SpanAttributes.AGENT_NAME], "Main Agent")
        self.assertEqual(agent_span.attributes[SpanAttributes.SESSION_ID], session_id)
        self.assertEqual(agent_span.attributes[SpanAttributes.INPUT_VALUE], "Reset my password.")
        self.assertEqual(agent_span.attributes[SpanAttributes.USER_ID], "u_001")
        self.assertEqual(agent_span.attributes[SpanAttributes.OUTPUT_VALUE], "Password reset instructions sent.")
        self.assertEqual(agent_span.attributes["issue.type"], "account_login")
        self.assertEqual(agent_span.attributes[SpanAttributes.TAG_TAGS], ["chat", "it-support", "agent:main-agent", "issue:account_login"])
        self.assertEqual(agent_span.attributes["case.status"], "open")
        case = conversation_service.get_case(conversation_service.get_session_cases(session_id)[0]["case_id"])
        self.assertEqual(case["issue_type"], "account_login")

    async def test_chat_updates_issue_type_from_specialist_tool_for_phoenix_attributes(self):
        fake_tracer = FakeTracer()
        session_id, _ = conversation_service.get_or_create_session()
        case_id = conversation_service.create_case(session_id, user_id="u_001")
        events = [
            FakeRunItemStreamEvent(
                "tool_called",
                SimpleNamespace(
                    raw_item=SimpleNamespace(name="consult_network_agent", arguments='{"input":"vpn issue"}')
                ),
            ),
            FakeRawResponsesStreamEvent("Please reconnect to VPN."),
        ]

        def fake_run_streamed(*, starting_agent, input, run_config):
            return FakeRunResult(
                replay_items=input + [{"role": "assistant", "content": "Please reconnect to VPN."}],
                last_agent_name="Main Agent",
                events=events,
            )

        async def consume_stream(response):
            return [chunk async for chunk in response.body_iterator]

        with patch("backend.main.OTEL_TRACER", fake_tracer), patch(
            "backend.main.build_user_context", return_value=""
        ), patch(
            "backend.main.Runner.run_streamed",
            side_effect=fake_run_streamed,
        ), patch(
            "backend.main.RunItemStreamEvent",
            FakeRunItemStreamEvent,
        ), patch(
            "backend.main.RawResponsesStreamEvent",
            FakeRawResponsesStreamEvent,
        ):
            response = await chat(ChatRequest(message="Help, something is broken.", session_id=session_id, user_id="u_001"))
            await consume_stream(response)

        agent_span = fake_tracer.spans[0]
        self.assertEqual(agent_span.attributes["issue.type"], "vpn_network")
        self.assertEqual(agent_span.attributes[SpanAttributes.TAG_TAGS], ["chat", "it-support", "agent:main-agent", "issue:vpn_network"])
        case = conversation_service.get_case(case_id)
        self.assertEqual(case["issue_type"], "vpn_network")

    def test_extract_visible_assistant_output_prefers_final_answer_message(self):
        items = [
            {
                "role": "assistant",
                "type": "message",
                "phase": "commentary",
                "content": [{"type": "output_text", "text": "I am checking that for you."}],
            },
            {
                "role": "assistant",
                "type": "message",
                "phase": "final_answer",
                "content": [{"type": "output_text", "text": "Use vpn-chi2.company.com and retry."}],
            },
        ]

        self.assertEqual(
            extract_visible_assistant_output(items, fallback="I am checking that for you."),
            "Use vpn-chi2.company.com and retry.",
        )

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
        self.assertIn("tool_events", tables)

    def test_get_agent_by_name_maps_legacy_triage_to_main(self):
        legacy = get_agent_by_name("Triage Agent")
        current = get_agent_by_name("Main Agent")
        self.assertIsNotNone(legacy)
        self.assertIsNotNone(current)
        self.assertEqual(legacy.name, "Main Agent")
        self.assertEqual(current.name, "Main Agent")

    async def test_chat_without_session_id_starts_new_session_each_time(self):
        captured_inputs = []

        def fake_run_streamed(*, starting_agent, input, run_config):
            captured_inputs.append(input)
            return FakeRunResult(
                replay_items=input + [{"role": "assistant", "content": "Acknowledged."}],
                last_agent_name="Main Agent",
            )

        async def consume_stream(response):
            return [chunk async for chunk in response.body_iterator]

        with patch("backend.main.build_user_context", return_value=""), patch(
            "backend.main.Runner.run_streamed",
            side_effect=fake_run_streamed,
        ):
            response_1 = await chat(ChatRequest(message="First message"))
            chunks_1 = await consume_stream(response_1)

            response_2 = await chat(ChatRequest(message="Second message"))
            chunks_2 = await consume_stream(response_2)

        def extract_session_id(chunks):
            for chunk in chunks:
                if '"type": "session"' in chunk:
                    payload = chunk[len("data: "):].strip()
                    return json.loads(payload)["session_id"]
            return None

        session_id_1 = extract_session_id(chunks_1)
        session_id_2 = extract_session_id(chunks_2)

        self.assertIsNotNone(session_id_1)
        self.assertIsNotNone(session_id_2)
        self.assertNotEqual(session_id_1, session_id_2)
        self.assertEqual(captured_inputs[0], [{"role": "user", "content": "First message"}])
        self.assertEqual(captured_inputs[1], [{"role": "user", "content": "Second message"}])


if __name__ == "__main__":
    unittest.main()
