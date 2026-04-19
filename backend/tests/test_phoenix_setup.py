import os
import sys
import unittest
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from backend.tracing.phoenix_setup import setup_phoenix_tracing


class PhoenixSetupTests(unittest.TestCase):
    def test_setup_phoenix_tracing_returns_none_when_disabled(self):
        with patch.dict(os.environ, {"PHOENIX_ENABLED": "false"}, clear=False):
            tracer_provider, phoenix_url = setup_phoenix_tracing()

        self.assertIsNone(tracer_provider)
        self.assertIsNone(phoenix_url)

    def test_setup_phoenix_tracing_returns_none_on_import_error(self):
        original_import = __import__

        def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
            if name == "phoenix.otel":
                raise ImportError("phoenix not installed")
            return original_import(name, globals, locals, fromlist, level)

        with patch.dict(os.environ, {"PHOENIX_ENABLED": "true"}, clear=False), patch(
            "builtins.__import__",
            side_effect=fake_import,
        ):
            tracer_provider, phoenix_url = setup_phoenix_tracing()

        self.assertIsNone(tracer_provider)
        self.assertIsNone(phoenix_url)

    def test_setup_phoenix_tracing_registers_provider_and_instrumentors(self):
        calls: dict[str, object] = {}
        fake_provider = SimpleNamespace()

        phoenix_module = ModuleType("phoenix")
        phoenix_otel_module = ModuleType("phoenix.otel")

        def fake_register(**kwargs):
            calls["register"] = kwargs
            return fake_provider

        phoenix_otel_module.register = fake_register
        phoenix_module.otel = phoenix_otel_module

        openinference_module = ModuleType("openinference")
        instrumentation_module = ModuleType("openinference.instrumentation")
        openai_module = ModuleType("openinference.instrumentation.openai")
        openai_agents_module = ModuleType("openinference.instrumentation.openai_agents")
        openai_agents_processor_module = ModuleType("openinference.instrumentation.openai_agents._processor")
        semconv_module = ModuleType("openinference.semconv")
        semconv_trace_module = ModuleType("openinference.semconv.trace")
        instrumentation_module.safe_json_dumps = lambda value: str(value)

        class FakeMessageAttributes:
            MESSAGE_ROLE = "message.role"
            MESSAGE_CONTENT = "message.content"

        class FakeSpanAttributes:
            INPUT_VALUE = "input.value"
            LLM_INPUT_MESSAGES = "llm.input_messages"
            OUTPUT_VALUE = "output.value"
            LLM_OUTPUT_MESSAGES = "llm.output_messages"

        semconv_trace_module.MessageAttributes = FakeMessageAttributes
        semconv_trace_module.SpanAttributes = FakeSpanAttributes
        semconv_module.trace = semconv_trace_module

        class FakeProcessor:
            def __init__(self, tracer):
                self.tracer = tracer

        openai_agents_processor_module.OpenInferenceTracingProcessor = FakeProcessor

        class FakeOpenAIInstrumentor:
            def instrument(self, **kwargs):
                calls["openai"] = kwargs

        class FakeOpenAIAgentsInstrumentor:
            def instrument(self, **kwargs):
                calls["openai_agents"] = kwargs

        openai_module.OpenAIInstrumentor = FakeOpenAIInstrumentor
        openai_agents_module.OpenAIAgentsInstrumentor = FakeOpenAIAgentsInstrumentor
        openai_agents_module._processor = openai_agents_processor_module
        instrumentation_module.openai = openai_module
        instrumentation_module.openai_agents = openai_agents_module
        openinference_module.instrumentation = instrumentation_module

        fake_modules = {
            "phoenix": phoenix_module,
            "phoenix.otel": phoenix_otel_module,
            "openinference": openinference_module,
            "openinference.instrumentation": instrumentation_module,
            "openinference.instrumentation.openai": openai_module,
            "openinference.instrumentation.openai_agents": openai_agents_module,
            "openinference.instrumentation.openai_agents._processor": openai_agents_processor_module,
            "openinference.semconv": semconv_module,
            "openinference.semconv.trace": semconv_trace_module,
        }

        env = {
            "PHOENIX_ENABLED": "true",
            "PHOENIX_COLLECTOR_ENDPOINT": "http://collector:4317",
            "PHOENIX_UI_BASE_URL": "http://phoenix-ui:6006",
            "PHOENIX_PROJECT_NAME": "test-project",
        }
        with patch.dict(sys.modules, fake_modules, clear=False), patch.dict(
            os.environ,
            env,
            clear=False,
        ):
            tracer_provider, phoenix_url = setup_phoenix_tracing("fallback-project")

        self.assertIs(tracer_provider, fake_provider)
        self.assertEqual(phoenix_url, "http://phoenix-ui:6006")
        self.assertEqual(
            calls["register"],
            {
                "project_name": "test-project",
                "endpoint": "http://collector:4317",
                "batch": True,
            },
        )
        self.assertEqual(calls["openai"], {"tracer_provider": fake_provider})
        self.assertEqual(calls["openai_agents"], {"tracer_provider": fake_provider})
        self.assertIsNotNone(openai_agents_processor_module.OpenInferenceTracingProcessor)
