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
        import phoenix as px
        from phoenix.otel import register
        from openinference.instrumentation.openai_agents import OpenAIAgentsInstrumentor

        # Launch Phoenix app (embedded)
        phoenix_app = px.launch_app()
        phoenix_url = phoenix_app.url
        logger.info(f"🔭 Phoenix tracing started at: {phoenix_url}")

        # Register OpenTelemetry tracer pointing to Phoenix
        tracer_provider = register(
            project_name=project_name,
            endpoint=f"{phoenix_url}/v1/traces",
        )

        # Auto-instrument OpenAI Agents SDK
        OpenAIAgentsInstrumentor().instrument(tracer_provider=tracer_provider)
        logger.info("✅ OpenAI Agents SDK instrumented with Phoenix tracing.")

        return phoenix_url

    except ImportError as e:
        logger.warning(
            f"Phoenix tracing packages not available ({e}). "
            "Install: pip install arize-phoenix openinference-instrumentation-openai-agents"
        )
        return None
    except Exception as e:
        logger.warning(f"Failed to initialize Phoenix tracing: {e}. Continuing without tracing.")
        return None
