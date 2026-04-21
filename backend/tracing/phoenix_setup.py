"""
Phoenix tracing setup for the IT Support Agent.

This module configures Phoenix via OpenInference native instrumentors for
OpenAI Agents SDK runs and direct OpenAI client calls.
"""

import logging
import os
from typing import Any, Optional

logger = logging.getLogger(__name__)


def setup_phoenix_tracing(
    project_name: str = "it-support-agent",
) -> tuple[Optional[Any], Optional[str]]:
    """
    Initialize Phoenix tracing and return the tracer provider and UI URL.
    """
    if os.getenv("PHOENIX_ENABLED", "true").lower() != "true":
        logger.info("Phoenix tracing disabled (PHOENIX_ENABLED != true)")
        return None, None

    try:
        from phoenix.otel import register
        from openinference.instrumentation.openai import OpenAIInstrumentor
        from openinference.instrumentation.openai_agents import OpenAIAgentsInstrumentor
        from openinference.instrumentation.openai_agents import _processor as openai_agents_processor

        from backend.tracing.phoenix_trace_enrichment import PhoenixTraceEnrichmentProcessor

        collector_endpoint = os.getenv("PHOENIX_COLLECTOR_ENDPOINT", "http://localhost:4317")
        ui_base_url = os.getenv("PHOENIX_UI_BASE_URL", "http://localhost:6006")
        project = os.getenv("PHOENIX_PROJECT_NAME", project_name)

        tracer_provider = register(
            project_name=project,
            endpoint=collector_endpoint,
            batch=True,
        )

        OpenAIInstrumentor().instrument(tracer_provider=tracer_provider)
        openai_agents_processor.OpenInferenceTracingProcessor = PhoenixTraceEnrichmentProcessor
        OpenAIAgentsInstrumentor().instrument(tracer_provider=tracer_provider)
        logger.info(
            "Phoenix tracing configured for project '%s' via collector '%s' using native OpenInference instrumentors.",
            project,
            collector_endpoint,
        )
        return tracer_provider, ui_base_url

    except ImportError as exc:
        logger.warning(
            "Phoenix tracing packages not available (%s). "
            "Install arize-phoenix-otel and OpenInference instrumentors.",
            exc,
        )
        return None, None
    except Exception as exc:
        logger.warning("Failed to initialize Phoenix tracing: %s. Continuing without tracing.", exc)
        return None, None
