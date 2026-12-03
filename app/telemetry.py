"""Keep trace delivery independent of chat execution."""

import logging
from contextlib import contextmanager
from contextvars import ContextVar

log = logging.getLogger(__name__)
routing_cost = ContextVar("routing_cost", default=None)


async def record_routing_cost(response):
    routing_cost.set(response.headers.get("x-litellm-response-cost"))


def report(method, **kwargs):
    try:
        return method(**kwargs)
    except Exception as exc:  # noqa: BLE001 - tracing is best effort
        log.warning("Langfuse operation failed (%s)", type(exc).__name__)
        return None


@contextmanager
def observation(root, name, **kwargs):
    span = report(root.start_observation, name=name, **kwargs) if root else None
    try:
        yield span
    except Exception as exc:
        if span:
            report(span.update, level="ERROR", status_message=type(exc).__name__)
        raise
    finally:
        if span:
            report(span.end)
