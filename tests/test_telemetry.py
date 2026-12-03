import asyncio

import httpx
from langfuse import Langfuse, propagate_attributes
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.connectors.langfuse import content, inject_trace_context, observation, report


def test_observations_are_active_and_exported_with_context(monkeypatch):
    monkeypatch.setenv("LANGFUSE_CAPTURE_CONTENT", "true")
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    client = Langfuse(
        public_key="test-telemetry",
        secret_key="secret",
        base_url="http://localhost:9999",
        tracer_provider=provider,
        span_exporter=exporter,
        should_export_span=lambda span: True,
    )
    with observation(client, "chat", input=content({"message": "hello"})) as root:
        with propagate_attributes(session_id="session-123"):
            with observation(
                root, "routing", as_type="generation", input=content("hello")
            ) as routing:
                with provider.get_tracer("test.framework").start_as_current_span(
                    "framework"
                ):
                    report(routing.update, output=content("decision"))
            report(root.update, output=content("answer"))
    client.flush()
    spans = {s.name: s for s in exporter.get_finished_spans()}
    assert set(spans) == {"chat", "routing", "framework"}
    assert spans["routing"].parent.span_id == spans["chat"].context.span_id
    assert spans["framework"].parent.span_id == spans["routing"].context.span_id
    assert spans["routing"].attributes["session.id"] == "session-123"
    assert "hello" in spans["routing"].attributes["langfuse.observation.input"]
    assert "decision" in spans["routing"].attributes["langfuse.observation.output"]
    client.shutdown()


def test_gateway_requests_receive_trace_context():
    provider = TracerProvider()
    request = httpx.Request("GET", "https://gateway.example")
    with provider.get_tracer("test").start_as_current_span("request"):
        asyncio.run(inject_trace_context(request))
    assert request.headers["traceparent"].startswith("00-")
    assert "baggage" not in request.headers


def test_content_capture_can_be_disabled(monkeypatch):
    monkeypatch.setenv("LANGFUSE_CAPTURE_CONTENT", "false")
    assert content({"prompt": "private"}) is None
