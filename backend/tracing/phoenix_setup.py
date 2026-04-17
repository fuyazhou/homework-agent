"""
Arize Phoenix tracing setup for IT Support Agent.
Runs embedded (in-process) — no separate server needed.
"""

import os
import logging
from typing import Optional

logger = logging.getLogger(__name__)


def setup_phoenix_tracing(project_name: str = "it-support-agent") -> Optional[str]:
    """
    Initialize Arize Phoenix for local observability tracing.
    
    Sets up:
    - Local Phoenix server (embedded, in-process)
    - OpenTelemetry span exporter to Phoenix
    - Auto-instrumentation for OpenAI Agents SDK
    
    Returns the Phoenix UI URL if enabled, None otherwise.
    """
    if os.getenv("PHOENIX_ENABLED", "true").lower() != "true":
        logger.info("Phoenix tracing disabled (PHOENIX_ENABLED != true)")
        return None

    try:
        from arize.otel import register
        from openinference.instrumentation.openai import OpenAIInstrumentor
        from openinference.instrumentation.openai_agents import OpenAIAgentsInstrumentor

        # Register OpenTelemetry tracer pointing to Arize Cloud
        tracer_provider = register(
            space_id="U3BhY2U6NDI1MTE6ekl0TQ==",
            api_key="ak-e6247d62-a91c-4532-a334-75fbc905155a-o0my7Bn_pZZFJoEefxfSKUe7N51QiZ-R",
            project_name=project_name,
        )

        # Auto-instrument both raw OpenAI calls and OpenAI Agents SDK
        # This sends data to Arize, NOT to OpenAI's internal trace endpoint.
        OpenAIInstrumentor().instrument(tracer_provider=tracer_provider)
        OpenAIAgentsInstrumentor().instrument(tracer_provider=tracer_provider)
        logger.info("✅ OpenAI & Agents SDK instrumented with Arize tracing.")

        return "https://app.arize.com"

    except ImportError as e:
        logger.warning(
            f"Arize tracing packages not available ({e}). "
            "Install: pip install arize-otel openinference-instrumentation-openai openinference-instrumentation-openai-agents"
        )
        return None
    except Exception as e:
        logger.warning(f"Failed to initialize Arize tracing: {e}. Continuing without tracing.")
        return None
