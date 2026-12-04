import json
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import interfaces


def test_model_interface(monkeypatch):
    app = FastAPI()
    app.include_router(interfaces.router)
    app.state.gateway = app.state.router = app.state.trace = None
    app.state.model = "reason"

    def build(gateway, router, model, history, trace):
        assert history == [{"role": "system", "content": "brief"}]

        async def run(query):
            assert query == "hello"
            yield {"type": "progress", "detail": "routing"}
            yield {"type": "delta", "value": "answer"}

        return run

    monkeypatch.setattr(interfaces, "build", build)
    client = TestClient(app)
    model = client.get("/v1/models").json()["data"][0]["id"]
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": "brief"},
            {"role": "user", "content": "hello"},
        ],
    }
    assert (
        client.post("/v1/chat/completions", json=body).json()["choices"][0]["message"][
            "content"
        ]
        == "answer"
    )
    frames = client.post(
        "/v1/chat/completions", json={**body, "stream": True}
    ).text.splitlines()
    assert frames[-2] == "data: [DONE]"
    assert json.loads(frames[2][6:])["choices"][0]["delta"] == {"content": "answer"}


def test_catalog():
    app = FastAPI()
    app.include_router(interfaces.router)

    async def request(method, path):
        if path == "openapi.json":
            return {"paths": {"/v1/mcp/server": {"get": {}}}}
        assert path == "v1/mcp/server"
        return [{"server_name": "search", "credentials": "hidden"}]

    app.state.gateway = SimpleNamespace(request=request)
    result = TestClient(app).get("/discovery").json()
    assert result["mcp-servers"]["items"] == [{"server_name": "search"}]
    assert result["agents"]["warnings"]


def test_model_interface_marks_downstream_failure_on_trace(monkeypatch):
    from langfuse import Langfuse
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
        InMemorySpanExporter,
    )
    from opentelemetry.trace.status import StatusCode

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    trace = Langfuse(
        public_key="test-a2a-failure",
        secret_key="test",
        base_url="http://localhost:9999",
        tracer_provider=provider,
        span_exporter=exporter,
    )
    app = FastAPI()
    app.include_router(interfaces.router)
    app.state.gateway = app.state.router = None
    app.state.trace = trace
    app.state.model = "reason"

    def build(*args):
        async def run(query):
            yield {"type": "resource_error", "value": {"error_code": "planner_failed"}}
            yield {"type": "delta", "value": "The agent reported a failure."}

        return run

    monkeypatch.setattr(interfaces, "build", build)
    response = TestClient(app).post(
        "/v1/chat/completions",
        json={
            "model": "enterprise-orchestrator",
            "messages": [{"role": "user", "content": "hello"}],
        },
    )
    assert response.status_code == 200
    assert (
        response.json()["choices"][0]["message"]["content"]
        == "The agent reported a failure."
    )
    trace.flush()
    root = next(
        span
        for span in exporter.get_finished_spans()
        if span.name == "chat.completions"
    )
    assert root.status.status_code == StatusCode.ERROR
    trace.shutdown()
