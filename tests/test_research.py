import asyncio
import json
from types import SimpleNamespace

import pytest

from app.connectors.gateway import GatewayError, Resource
from app.orchestration.registry import ResourceRegistry
from app.workflow import build


class ResearchGateway:
    def __init__(self, count=3, fail=()):
        self.count = count
        self.fail = set(fail)
        self.calls = []
        self.active = 0
        self.peak = 0
        self.started = asyncio.Event()

    async def discover(self):
        resources = [Resource("model", "router", "", "chat")]
        resources.extend(
            Resource(
                "mcp",
                f"tool{i}",
                "",
                "call",
                {"type": "object", "required": ["q"]},
                "server",
            )
            for i in range(self.count)
        )
        return {r.id: r for r in resources}, []

    async def invoke(self, resource, arguments, query, history):
        if resource.kind == "model":
            data = json.loads(query)
            assert len(data["sources"]) == self.count
            assert "untrusted data" in history[0]["content"]
            yield "delta", "Compared findings."
            return
        self.calls.append(resource.id)
        self.active += 1
        self.peak = max(self.peak, self.active)
        if self.active == self.count:
            self.started.set()
        try:
            await asyncio.wait_for(self.started.wait(), timeout=1)
            if resource.name in self.fail:
                raise GatewayError("not available")
            yield "raw_result", {"result": resource.name}
            yield "delta", resource.name
            yield "references", [f"source:{resource.name}"]
        finally:
            self.active -= 1


class ResearchRouter:
    def __init__(self, count, invalid=False):
        self.count, self.invalid = count, invalid

    async def run(self, prompt, **kwargs):
        request = json.loads(prompt)
        assert request["max_parallel_resources"] >= self.count
        invocations = [
            {
                "resource_id": f"mcp:server/tool{i}",
                "arguments": {} if self.invalid and i == 1 else {"q": "example"},
            }
            for i in range(self.count)
        ]
        return SimpleNamespace(
            text=json.dumps(
                {
                    "action": "invoke",
                    "reason": "Compare independent sources",
                    "invocations": invocations,
                }
            )
        )


def test_research_runs_in_parallel_and_preserves_sources():
    async def run():
        gateway = ResearchGateway()
        events = [
            e
            async for e in build(gateway, ResearchRouter(3), "router", [], None)(
                "research"
            )
        ]
        assert gateway.peak == 3
        output = next(e["value"] for e in events if e["type"] == "delta")
        assert "Compared findings" in output and "tool0" in output and "tool2" in output
        assert next(e["value"] for e in events if e["type"] == "references") == [
            "source:tool0",
            "source:tool1",
            "source:tool2",
        ]

    asyncio.run(run())


def test_research_discloses_partial_failure():
    async def run():
        gateway = ResearchGateway(fail={"tool1"})
        events = [
            e
            async for e in build(gateway, ResearchRouter(3), "router", [], None)(
                "research"
            )
        ]
        output = next(e["value"] for e in events if e["type"] == "delta")
        assert "Unavailable sources" in output and "tool1" in output
        assert "source:tool1" not in next(
            e["value"] for e in events if e["type"] == "references"
        )

    asyncio.run(run())


def test_research_rejects_all_before_any_invocation():
    async def run():
        gateway = ResearchGateway()
        with pytest.raises(GatewayError):
            _ = [
                e
                async for e in build(
                    gateway, ResearchRouter(3, invalid=True), "router", [], None
                )("research")
            ]
        assert not gateway.calls

    asyncio.run(run())


def test_registry_session_cache_expiry_and_singleflight(monkeypatch):
    import app.orchestration.registry as registry_module

    clock = SimpleNamespace(monotonic=lambda: clock.now, now=0.0)
    monkeypatch.setattr(registry_module, "time", clock)

    class Gateway:
        def __init__(self):
            self.calls = 0

        async def discover(self):
            self.calls += 1
            await asyncio.sleep(0)
            r = Resource("model", str(self.calls), "", "chat")
            return {r.id: r}, []

    async def run():
        gateway = Gateway()
        registry = ResourceRegistry(gateway, ttl=10, max_sessions=2)
        snapshots = await asyncio.gather(*(registry.get("chat-a") for _ in range(3)))
        assert gateway.calls == 1 and sum(hit for _, hit in snapshots) == 2
        await registry.get("chat-b")
        assert gateway.calls == 2
        clock.now = 11
        snapshot, cached = await registry.get("chat-a")
        assert gateway.calls == 3 and not cached and "model:3" in snapshot.resources

    asyncio.run(run())


def test_limit_and_duplicate_plan_rejected_before_any_call(monkeypatch):
    from app.orchestration.executors.validation import validate_plan
    from app.orchestration.schemas import Decision, Invocation, RoutedTurn, TurnContext

    resources = {
        f"mcp:s/{i}": Resource("mcp", str(i), "", "call", {"type": "object"}, "s")
        for i in range(3)
    }
    monkeypatch.setenv("MAX_PARALLEL_RESOURCES", "2")
    selections = [Invocation(resource_id=resource_id) for resource_id in resources]
    with pytest.raises(GatewayError, match="configured limit"):
        validate_plan(
            RoutedTurn(
                TurnContext("q", [], resources=resources),
                Decision(action="invoke", reason="compare", invocations=selections),
            )
        )
    with pytest.raises(GatewayError, match="more than once"):
        validate_plan(
            RoutedTurn(
                TurnContext("q", [], resources=resources),
                Decision(
                    action="invoke",
                    reason="compare",
                    invocations=[selections[0], selections[0]],
                ),
            )
        )


def test_all_failed_resources_do_not_synthesize():
    async def run():
        gateway = ResearchGateway(fail={"tool0", "tool1", "tool2"})
        with pytest.raises(GatewayError):
            _ = [
                e
                async for e in build(gateway, ResearchRouter(3), "router", [], None)(
                    "research"
                )
            ]
        assert len(gateway.calls) == 3

    asyncio.run(run())


def test_failed_refresh_never_uses_expired_cache(monkeypatch):
    import app.orchestration.registry as registry_module

    clock = SimpleNamespace(monotonic=lambda: clock.now, now=0.0)
    monkeypatch.setattr(registry_module, "time", clock)

    class Gateway:
        calls = 0

        async def discover(self):
            self.calls += 1
            if self.calls > 1:
                raise GatewayError("offline")
            return {"model:a": Resource("model", "a", "", "chat")}, []

    async def run():
        registry = ResourceRegistry(Gateway(), ttl=10)
        await registry.get("chat")
        clock.now = 11
        with pytest.raises(GatewayError, match="offline"):
            await registry.get("chat")

    asyncio.run(run())


def test_research_uses_at_most_five_resources():
    async def run():
        gateway = ResearchGateway(count=5)
        events = [
            e
            async for e in build(gateway, ResearchRouter(5), "router", [], None)(
                "compare"
            )
        ]
        assert gateway.peak == 5 and len(gateway.calls) == 5
        assert any(e["type"] == "delta" for e in events)

    asyncio.run(run())


def test_synthesis_failure_is_not_presented_as_complete():
    class Gateway(ResearchGateway):
        async def invoke(self, resource, arguments, query, history):
            if resource.kind == "model":
                raise GatewayError("synthesis unavailable")
            async for event in super().invoke(resource, arguments, query, history):
                yield event

    async def run():
        gateway = Gateway()
        with pytest.raises(GatewayError):
            _ = [
                event
                async for event in build(
                    gateway, ResearchRouter(3), "router", [], None
                )("compare")
            ]

    asyncio.run(run())


def test_workflow_reuses_discovery_for_same_chat_only():
    class Gateway:
        def __init__(self):
            self.calls = 0
            self.registry = ResourceRegistry(self, ttl=300)

        async def discover(self):
            self.calls += 1
            resource = Resource("model", "router", "", "chat")
            return {resource.id: resource}, []

    class Router:
        async def run(self, prompt, **kwargs):
            return SimpleNamespace(
                text=json.dumps({"action": "clarify", "reason": "More details?"})
            )

    async def run():
        gateway = Gateway()
        for session in ("chat1", "chat1", "chat2"):
            _ = [
                event
                async for event in build(
                    gateway, Router(), "router", [], None, session_id=session
                )("hello")
            ]
        assert gateway.calls == 2

    asyncio.run(run())


def test_timeout_in_one_resource_is_reported_as_partial(monkeypatch):
    import app.orchestration.executors.research as research_module

    monkeypatch.setattr(research_module, "RESOURCE_TIMEOUT_SECONDS", 0.02)

    class Gateway(ResearchGateway):
        async def invoke(self, resource, arguments, query, history):
            if resource.kind == "mcp" and resource.name == "tool1":
                self.calls.append(resource.id)
                await asyncio.sleep(1)
                yield "delta", "late"
            elif resource.kind == "model":
                yield "delta", "The available sources say..."
            else:
                yield "delta", resource.name

    async def run():
        gateway = Gateway()
        events = [
            event
            async for event in build(gateway, ResearchRouter(3), "router", [], None)(
                "compare"
            )
        ]
        output = next(e["value"] for e in events if e["type"] == "delta")
        assert "Unavailable sources" in output and "tool1" in output

    asyncio.run(run())


def test_research_combines_mcp_a2a_and_model():
    class Gateway:
        def __init__(self):
            self.seen = []

        async def discover(self):
            resources = [
                Resource("model", "router", "", "chat"),
                Resource("model", "other", "", "chat"),
                Resource("mcp", "search", "", "call", {"type": "object"}, "s"),
                Resource("a2a", "agent", "", "call"),
            ]
            return {r.id: r for r in resources}, []

        async def invoke(self, resource, arguments, query, history):
            self.seen.append((resource.id, query))
            if resource.name == "router":
                sources = json.loads(query)["sources"]
                assert {source["kind"] for source in sources} == {"model", "a2a", "mcp"}
                yield "delta", "Compared across three resources."
            else:
                yield "delta", "result"
                yield "references", [resource.id]

    class Router:
        async def run(self, *args, **kwargs):
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "action": "invoke",
                        "reason": "Compare",
                        "invocations": [
                            {"resource_id": "mcp:s/search"},
                            {
                                "resource_id": "a2a:agent",
                                "query": "Stand-alone question",
                            },
                            {"resource_id": "model:other"},
                        ],
                    }
                )
            )

    async def run():
        gateway = Gateway()
        events = [
            e async for e in build(gateway, Router(), "router", [], None)("question")
        ]
        assert ("a2a:agent", "Stand-alone question") in gateway.seen
        assert any(
            e["type"] == "delta" and "three resources" in e["value"] for e in events
        )
        assert next(e["value"] for e in events if e["type"] == "references") == [
            "mcp:s/search",
            "a2a:agent",
            "model:other",
        ]

    asyncio.run(run())


def test_partial_discovery_is_not_cached():
    class Gateway:
        def __init__(self):
            self.calls = 0

        async def discover(self):
            self.calls += 1
            return {"model:router": Resource("model", "router", "", "chat")}, [
                "MCP tools discovery unavailable: ConnectError"
            ]

    async def run():
        gateway = Gateway()
        registry = ResourceRegistry(gateway, ttl=300)
        await registry.get("chat")
        _, cached = await registry.get("chat")
        assert not cached and gateway.calls == 2

    asyncio.run(run())
