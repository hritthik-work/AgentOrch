import asyncio
import json
from contextlib import contextmanager
from types import SimpleNamespace

from app.connectors.gateway import Resource
from app.orchestration.coverage import expand_plan
from app.orchestration.executors.assessment import assess
from app.orchestration.schemas import (
    CoverageAssessment,
    Decision,
    RoutedTurn,
    TurnContext,
)
from app.workflow import build


def resources():
    values = [
        Resource("model", "router", "", "chat"),
        Resource(
            "mcp",
            "primary",
            "enterprise",
            "call",
            {"type": "object", "required": ["q"]},
            "internal",
        ),
        Resource(
            "mcp",
            "other",
            "same server",
            "call",
            {"type": "object", "required": ["q"]},
            "internal",
        ),
        Resource(
            "mcp",
            "web",
            "public",
            "call",
            {"type": "object", "required": ["query"]},
            "web",
        ),
        Resource(
            "mcp",
            "invalid",
            "",
            "call",
            {"type": "object", "required": ["required"]},
            "invalid",
        ),
        Resource("a2a", "agent", "", "call"),
    ]
    return {resource.id: resource for resource in values}


def initial_turn():
    return RoutedTurn(
        TurnContext("find information", [], resources=resources()),
        Decision(
            action="invoke",
            resource_id="mcp:internal/primary",
            arguments={"q": "example"},
            reason="search",
        ),
    )


def assessment(score=0.3, recommended=True):
    return CoverageAssessment.model_validate(
        {
            "research_recommended": recommended,
            "coverage_score": score,
            "candidates": [
                {
                    "resource_id": "mcp:internal/other",
                    "arguments": {"q": "example"},
                    "relevance": 0.99,
                },
                {
                    "resource_id": "mcp:invalid/invalid",
                    "arguments": {},
                    "relevance": 0.98,
                },
                {"resource_id": "mcp:unknown/tool", "arguments": {}, "relevance": 0.97},
                {
                    "resource_id": "mcp:web/web",
                    "arguments": {"query": "example"},
                    "relevance": 0.9,
                },
                {
                    "resource_id": "a2a:agent",
                    "query": "find information about example",
                    "relevance": 0.8,
                },
                {"resource_id": "model:router", "relevance": 0.2},
            ],
        }
    )


def test_low_coverage_adds_valid_distinct_relevant_sources(monkeypatch):
    monkeypatch.setenv("MAX_PARALLEL_RESOURCES", "5")
    decision, details = expand_plan(initial_turn(), assessment())
    assert [item.resource_id for item in decision.invocations] == [
        "mcp:internal/primary",
        "mcp:web/web",
        "a2a:agent",
    ]
    assert details["score_type"] == "uncalibrated_model_estimate"
    assert {item["reason"] for item in details["rejected"]} == {
        "same_source_group",
        "invalid_invocation",
        "unavailable",
        "below_relevance_threshold",
    }


def test_high_coverage_still_meets_research_minimum_but_no_more(monkeypatch):
    monkeypatch.setenv("MAX_PARALLEL_RESOURCES", "5")
    decision, details = expand_plan(initial_turn(), assessment(score=0.99))
    assert len(decision.invocations) == 2
    assert details["added"] == ["mcp:web/web"]


def test_no_research_recommendation_leaves_original_plan():
    decision, details = expand_plan(initial_turn(), assessment(recommended=False))
    assert decision.resource_id == "mcp:internal/primary" and not decision.invocations
    assert not details["added"]


def test_threshold_and_maximum_are_enforced(monkeypatch):
    monkeypatch.setenv("MAX_PARALLEL_RESOURCES", "2")
    monkeypatch.setenv("RESEARCH_RELEVANCE_THRESHOLD", "0.85")
    decision, details = expand_plan(initial_turn(), assessment())
    assert len(decision.invocations) == 2 and details["added"] == ["mcp:web/web"]


def test_assessment_reports_metadata_and_filters_invalid_candidates(monkeypatch):
    monkeypatch.setenv("MAX_PARALLEL_RESOURCES", "5")
    updates = []

    class Span:
        def update(self, **kwargs):
            updates.append(kwargs)

    class Root:
        @contextmanager
        def start_as_current_observation(self, **kwargs):
            assert kwargs["name"] == "routing.coverage_assessment"
            yield Span()

    class Router:
        async def run(self, prompt, **kwargs):
            assert json.loads(prompt)["task"] == "assess_coverage"
            return SimpleNamespace(text=assessment().model_dump_json())

    decision, details = asyncio.run(assess(initial_turn(), Router(), "router", Root()))
    assert len(decision.invocations) == 3
    assert any(
        update.get("metadata", {}).get("coverage_score") == 0.3 for update in updates
    )
    assert details["added"] == ["mcp:web/web", "a2a:agent"]


def test_invalid_assessment_falls_back_explicitly():
    class Router:
        async def run(self, *args, **kwargs):
            return SimpleNamespace(text="not-json")

    initial = initial_turn()
    decision, details = asyncio.run(assess(initial, Router(), "router", None))
    assert decision is initial.decision and details["assessment_failed"]


def test_no_extra_assessment_when_disabled_by_limit(monkeypatch):
    monkeypatch.setenv("MAX_PARALLEL_RESOURCES", "1")

    class Router:
        async def run(self, *args, **kwargs):
            raise AssertionError("must not run")

    _, details = asyncio.run(assess(initial_turn(), Router(), "router", None))
    assert details is None


def test_end_to_end_single_route_is_expanded_before_parallel_invocation(monkeypatch):
    monkeypatch.setenv("MAX_PARALLEL_RESOURCES", "5")

    class Gateway:
        def __init__(self):
            self.calls = []

        async def discover(self):
            return resources(), []

        async def invoke(self, resource, arguments, query, history):
            self.calls.append(resource.id)
            if resource.name == "router":
                assert len(json.loads(query)["sources"]) == 3
                yield "delta", "Compared the available evidence."
            else:
                yield "delta", "source result"
                yield "references", [resource.id]

    class Router:
        def __init__(self):
            self.tasks = []

        async def run(self, prompt, **kwargs):
            task = json.loads(prompt)["task"]
            self.tasks.append(task)
            return SimpleNamespace(
                text=initial_turn().decision.model_dump_json()
                if task == "route"
                else assessment().model_dump_json()
            )

    async def run():
        gateway, router = Gateway(), Router()
        events = [
            event
            async for event in build(gateway, router, "router", [], None)(
                "find information"
            )
        ]
        assert router.tasks == ["route", "assess_coverage"]
        assert set(gateway.calls) == {
            "mcp:internal/primary",
            "mcp:web/web",
            "a2a:agent",
            "model:router",
        }
        assert any(
            event.get("type") == "progress"
            and "selected 3 resources" in event["detail"]
            for event in events
        )
        assert any(
            event.get("type") == "delta" and "Compared" in event["value"]
            for event in events
        )

    asyncio.run(run())


def test_coverage_metadata_is_exported_in_langfuse_trace(monkeypatch):
    from langfuse import Langfuse
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
        InMemorySpanExporter,
    )

    from app.connectors.langfuse import observation

    monkeypatch.setenv("LANGFUSE_CAPTURE_CONTENT", "false")
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    client = Langfuse(
        public_key="test-coverage",
        secret_key="test",
        base_url="http://localhost:9999",
        tracer_provider=provider,
        span_exporter=exporter,
    )

    class Router:
        async def run(self, *args, **kwargs):
            return SimpleNamespace(text=assessment().model_dump_json())

    with observation(client, "root") as root:
        asyncio.run(assess(initial_turn(), Router(), "router", root))
    client.flush()
    span = next(
        s
        for s in exporter.get_finished_spans()
        if s.name == "routing.coverage_assessment"
    )
    assert "uncalibrated_model_estimate" in str(span.attributes)
    assert "coverage_score" in str(span.attributes)
    assert "candidate_scores" in str(span.attributes)
    assert "relevance_threshold" in str(span.attributes)
    assert "mcp:web/web" in str(span.attributes)
    assert "langfuse.observation.input" not in span.attributes
    client.shutdown()


def test_focused_harness_dispatches_tasks():
    from app.agents.harness import RoutingHarness

    calls = []

    class Agent:
        def __init__(self, name):
            self.name = name

        async def run(self, prompt, **kwargs):
            calls.append(self.name)
            return self.name

    async def run():
        harness = RoutingHarness(Agent("route"), Agent("assess"))
        assert await harness.run('{"task":"route"}') == "route"
        assert await harness.run('{"task":"assess_coverage"}') == "assess"

    asyncio.run(run())
    assert calls == ["route", "assess"]


def test_coverage_target_unmet_is_reported_when_no_valid_alternatives():
    class Gateway:
        async def discover(self):
            return resources(), []

        async def invoke(self, resource, arguments, query, history):
            yield "delta", "single-source result"

    class Router:
        async def run(self, prompt, **kwargs):
            task = json.loads(prompt)["task"]
            value = (
                initial_turn().decision.model_dump()
                if task == "route"
                else {
                    "research_recommended": True,
                    "coverage_score": 0.2,
                    "candidates": [],
                }
            )
            return SimpleNamespace(text=json.dumps(value))

    async def run():
        events = [
            event
            async for event in build(Gateway(), Router(), "router", [], None)(
                "find information"
            )
        ]
        assert any(
            event.get("type") == "progress"
            and "coverage target unmet" in event["detail"]
            for event in events
        )

    asyncio.run(run())
