from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional

from openinference.instrumentation import safe_json_dumps
from openinference.instrumentation.openai_agents._processor import OpenInferenceTracingProcessor
from openinference.semconv.trace import MessageAttributes, SpanAttributes

PHOENIX_ROOT_INPUT_VALUE = "phoenix.root.input.value"
PHOENIX_ROOT_INPUT_MESSAGES = "phoenix.root.input.messages"
PHOENIX_ROOT_OUTPUT_VALUE = "phoenix.root.output.value"
PHOENIX_ROOT_OUTPUT_MESSAGES = "phoenix.root.output.messages"


def build_phoenix_input_metadata(runner_input: list[dict[str, Any]]) -> dict[str, Any]:
    messages = _normalize_messages(runner_input)
    metadata: dict[str, Any] = {}
    if messages:
        metadata[PHOENIX_ROOT_INPUT_MESSAGES] = messages
        metadata[PHOENIX_ROOT_INPUT_VALUE] = messages[-1]["content"]
    elif runner_input:
        metadata[PHOENIX_ROOT_INPUT_VALUE] = safe_json_dumps(runner_input)
    return metadata


def set_phoenix_output_metadata(trace_metadata: dict[str, Any], assistant_content: str) -> None:
    if not assistant_content:
        return
    trace_metadata[PHOENIX_ROOT_OUTPUT_VALUE] = assistant_content
    trace_metadata[PHOENIX_ROOT_OUTPUT_MESSAGES] = [
        {"role": "assistant", "content": assistant_content}
    ]


class PhoenixTraceEnrichmentProcessor(OpenInferenceTracingProcessor):
    def on_trace_start(self, trace) -> None:
        super().on_trace_start(trace)
        root_span = self._root_spans.get(trace.trace_id)
        if root_span:
            _apply_value_attribute(
                root_span,
                SpanAttributes.INPUT_VALUE,
                _metadata_value(trace, PHOENIX_ROOT_INPUT_VALUE),
            )
            _apply_message_attributes(
                root_span,
                SpanAttributes.LLM_INPUT_MESSAGES,
                _metadata_messages(trace, PHOENIX_ROOT_INPUT_MESSAGES),
            )

    def on_trace_end(self, trace) -> None:
        root_span = self._root_spans.get(trace.trace_id)
        if root_span:
            _apply_value_attribute(
                root_span,
                SpanAttributes.OUTPUT_VALUE,
                _metadata_value(trace, PHOENIX_ROOT_OUTPUT_VALUE),
            )
            _apply_message_attributes(
                root_span,
                SpanAttributes.LLM_OUTPUT_MESSAGES,
                _metadata_messages(trace, PHOENIX_ROOT_OUTPUT_MESSAGES),
            )
        super().on_trace_end(trace)


def _metadata_value(trace, key: str) -> Optional[str]:
    metadata = getattr(trace, "metadata", None) or {}
    value = metadata.get(key)
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return safe_json_dumps(value)


def _metadata_messages(trace, key: str) -> list[dict[str, str]]:
    metadata = getattr(trace, "metadata", None) or {}
    value = metadata.get(key)
    if not isinstance(value, list):
        return []
    return _normalize_messages(value)


def _apply_value_attribute(span, key: str, value: Optional[str]) -> None:
    if value:
        span.set_attribute(key, value)


def _apply_message_attributes(span, prefix: str, messages: list[dict[str, str]]) -> None:
    for idx, msg in enumerate(messages):
        span.set_attribute(f"{prefix}.{idx}.{MessageAttributes.MESSAGE_ROLE}", msg["role"])
        span.set_attribute(f"{prefix}.{idx}.{MessageAttributes.MESSAGE_CONTENT}", msg["content"])


def _normalize_messages(items: Iterable[Any]) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        role = item.get("role")
        if not isinstance(role, str):
            continue
        content = _extract_message_content(item.get("content"))
        if content is None:
            continue
        messages.append({"role": role, "content": content})
    return messages


def _extract_message_content(content: Any) -> Optional[str]:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        text_parts: list[str] = []
        for part in content:
            if not isinstance(part, Mapping):
                continue
            text = part.get("text")
            if isinstance(text, str):
                text_parts.append(text)
                continue
            if part.get("type") in {"input_text", "output_text", "text"} and isinstance(
                part.get("content"), str
            ):
                text_parts.append(part["content"])
        if text_parts:
            return "\n".join(text_parts)
        return safe_json_dumps(content)
    if content is None:
        return None
    if isinstance(content, Mapping):
        return safe_json_dumps(content)
    return str(content)
