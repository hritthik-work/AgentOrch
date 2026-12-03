"""Keep trace delivery independent of chat execution."""

import logging
import os
from contextlib import contextmanager
from contextvars import ContextVar

from agent_framework.observability import enable_instrumentation
from langfuse import Langfuse
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

log = logging.getLogger(__name__)
routing_cost = ContextVar("routing_cost", default=None)


async def record_routing_cost(response):
    routing_cost.set(response.headers.get("x-litellm-response-cost"))


async def inject_trace_context(request):
    """Propagate W3C trace context to the configured gateway, without baggage."""
    TraceContextTextMapPropagator().inject(request.headers)


def report(method, *args, **kwargs):
    try:
        return method(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001 - tracing is best effort
        log.warning("Langfuse operation failed (%s)", type(exc).__name__)
        return None


def create_client(**kwargs):
    """Create a tracing client without making tracing a startup requirement."""
    client = report(Langfuse, should_export_span=lambda span: True, **kwargs)
    if client:
        enable_instrumentation(enable_sensitive_data=capture_content())
    return client


def capture_content():
    return os.getenv("LANGFUSE_CAPTURE_CONTENT", "true").lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def content(value):
    return value if capture_content() else None


@contextmanager
def observation(root, name, **kwargs):
    manager = (
        report(root.start_as_current_observation, name=name, **kwargs) if root else None
    )
    span = report(manager.__enter__) if manager else None
    try:
        yield span
    except Exception as exc:
        if span:
            report(span.update, level="ERROR", status_message=type(exc).__name__)
        raise
    finally:
        if manager and span:
            report(manager.__exit__, None, None, None)
