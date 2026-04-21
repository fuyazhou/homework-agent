import unittest
from types import SimpleNamespace

from backend.tracing.phoenix_trace_enrichment import (
    PHOENIX_ROOT_INPUT_MESSAGES,
    PHOENIX_ROOT_INPUT_VALUE,
    PHOENIX_ROOT_OUTPUT_MESSAGES,
    PHOENIX_ROOT_OUTPUT_VALUE,
    PhoenixTraceEnrichmentProcessor,
    build_phoenix_input_metadata,
    set_phoenix_output_metadata,
)


class FakeOtelSpan:
    def __init__(self, name, attributes=None):
        self.name = name
        self.attributes = dict(attributes or {})
        self.status = None
        self.ended = False

    def set_attribute(self, key, value):
        self.attributes[key] = value

    def set_status(self, status):
        self.status = status

    def end(self, end_time=None):
        self.ended = True


class FakeTracer:
    def __init__(self):
        self.spans = []

    def start_span(self, name, attributes=None, **kwargs):
        span = FakeOtelSpan(name=name, attributes=attributes)
        self.spans.append(span)
        return span


class PhoenixTraceEnrichmentTests(unittest.TestCase):
    def test_build_phoenix_input_metadata_extracts_visible_messages(self):
        metadata = build_phoenix_input_metadata(
            [
                {"role": "system", "content": "You are helpful."},
                {"role": "user", "content": "Reset my password."},
            ]
        )

        self.assertEqual(metadata[PHOENIX_ROOT_INPUT_VALUE], "Reset my password.")
        self.assertEqual(
            metadata[PHOENIX_ROOT_INPUT_MESSAGES],
            [
                {"role": "system", "content": "You are helpful."},
                {"role": "user", "content": "Reset my password."},
            ],
        )

    def test_set_phoenix_output_metadata_adds_output_value_and_message(self):
        metadata = {}

        set_phoenix_output_metadata(metadata, "Password reset instructions sent.")

        self.assertEqual(
            metadata,
            {
                PHOENIX_ROOT_OUTPUT_VALUE: "Password reset instructions sent.",
                PHOENIX_ROOT_OUTPUT_MESSAGES: [
                    {"role": "assistant", "content": "Password reset instructions sent."}
                ],
            },
        )

    def test_processor_sets_root_span_input_and_output_attributes_from_trace_metadata(self):
        tracer = FakeTracer()
        processor = PhoenixTraceEnrichmentProcessor(tracer)
        trace = SimpleNamespace(
            name="it_support_chat",
            trace_id="trace_test",
            metadata={
                PHOENIX_ROOT_INPUT_VALUE: "Reset my password.",
                PHOENIX_ROOT_INPUT_MESSAGES: [
                    {"role": "user", "content": "Reset my password."},
                ],
                PHOENIX_ROOT_OUTPUT_VALUE: "Password reset instructions sent.",
                PHOENIX_ROOT_OUTPUT_MESSAGES: [
                    {
                        "role": "assistant",
                        "content": "Password reset instructions sent.",
                    }
                ],
            },
        )

        processor.on_trace_start(trace)
        processor.on_trace_end(trace)

        root_span = tracer.spans[0]
        self.assertEqual(root_span.attributes["input.value"], "Reset my password.")
        self.assertEqual(root_span.attributes["llm.input_messages.0.message.role"], "user")
        self.assertEqual(
            root_span.attributes["llm.input_messages.0.message.content"],
            "Reset my password.",
        )
        self.assertEqual(
            root_span.attributes["output.value"],
            "Password reset instructions sent.",
        )
        self.assertEqual(root_span.attributes["llm.output_messages.0.message.role"], "assistant")
        self.assertEqual(
            root_span.attributes["llm.output_messages.0.message.content"],
            "Password reset instructions sent.",
        )

