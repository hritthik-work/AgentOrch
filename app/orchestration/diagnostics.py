"""Structured, request-correlated orchestration diagnostics."""

import json
import logging
import os
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import uuid4

logger = logging.getLogger("app.orchestration")
workflow_id = ContextVar("orchestration_workflow_id", default=None)
trace_id = ContextVar("orchestration_trace_id", default=None)
execution_id = ContextVar("orchestration_execution_id", default=None)


@contextmanager
def execution(value):
    token = execution_id.set(value)
    try:
        yield
    finally:
        execution_id.reset(token)


def start(root):
    return workflow_id.set(uuid4().hex), trace_id.set(getattr(root, "trace_id", None))


def reset(tokens):
    workflow_id.reset(tokens[0])
    trace_id.reset(tokens[1])


def content_enabled():
    return os.getenv("ORCH_LOG_CONTENT", "false").lower() in ("1", "true", "yes", "on")


def event(stage, *, level=logging.INFO, sensitive=None, **fields):
    payload = {
        "workflow_id": workflow_id.get(),
        "execution_id": execution_id.get(),
        "trace_id": trace_id.get(),
        "stage": stage,
        **fields,
    }
    if content_enabled() and sensitive is not None:
        payload["content"] = sensitive
    logger.log(
        level, "orchestration %s", json.dumps(payload, default=str, ensure_ascii=False)
    )
