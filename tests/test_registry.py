import asyncio
import json
from types import SimpleNamespace

import pytest

from app.connectors.gateway import GatewayError, Resource
from app.orchestration.registry import ResourceRegistry
from app.workflow import build


def test_registry_refresh_replaces_snapshot_and_preserves_last_snapshot_on_error():
    class Gateway:
        def __init__(self):
            self.calls = 0

        async def discover(self):
            self.calls += 1
            if self.calls == 3:
                raise GatewayError("offline")
            resource = Resource("model", str(self.calls), "", "chat")
            return {resource.id: resource}, []

    async def run():
        registry = ResourceRegistry(Gateway())
        first = await registry.refresh()
        second = await registry.refresh()
        assert list(first.resources) == ["model:1"]
        assert list(second.resources) == ["model:2"]
        with pytest.raises(GatewayError):
            await registry.refresh()
        assert registry.snapshot is second
        with pytest.raises(TypeError):
            second.resources["bad"] = None

    asyncio.run(run())


def test_workflow_routes_using_current_registry_and_conversation():
    class Gateway:
        def __init__(self):
            self.registry = ResourceRegistry(self)
            self.calls = []
            self.available = True

        async def discover(self):
            resources = [Resource("model", "router", "", "chat")]
            if self.available:
                resources.append(
                    Resource(
                        "mcp",
                        "search",
                        "Find enterprise policies",
                        "call",
                        {"type": "object", "required": ["query"]},
                        "s",
                    )
                )
            return {resource.id: resource for resource in resources}, []

        async def invoke(self, resource, arguments, query, history):
            self.calls.append((resource.id, arguments, history))
            yield "delta", "found policy"

    class Router:
        async def run(self, prompt, **kwargs):
            data = json.loads(prompt)
            assert data["history"][0]["content"] == "Find the travel policy"
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "action": "invoke",
                        "resource_id": "mcp:s/search",
                        "arguments": {"query": "travel reimbursement limit"},
                        "reason": "Search the policy",
                    }
                )
            )

    async def run():
        gateway = Gateway()
        workflow = build(
            gateway,
            Router(),
            "router",
            [{"role": "user", "content": "Find the travel policy"}],
            None,
        )
        events = [event async for event in workflow("What is the limit?")]
        assert any(
            e.get("type") == "delta"
            and "found policy" in e["value"]
            and "MCP tool" in e["value"]
            for e in events
        )
        assert gateway.calls[0][0] == "mcp:s/search"
        gateway.available = False
        with pytest.raises(GatewayError):
            _ = [event async for event in workflow("What is the limit?")]
        assert len(gateway.calls) == 2

    asyncio.run(run())


def test_mcp_response_synthesis_uses_raw_data_and_preserves_sources():
    class Gateway:
        async def discover(self):
            resources = [
                Resource("model", "router", "", "chat"),
                Resource("mcp", "search", "search", "call", {"type": "object"}, "s"),
            ]
            return {r.id: r for r in resources}, []

        async def invoke(self, resource, arguments, query, history):
            if resource.kind == "mcp":
                yield (
                    "raw_result",
                    {"structuredContent": {"count": 3, "rows": [["brake", 3]]}},
                )
                yield "delta", "raw data"
                yield "references", [{"url": "https://example.com/source"}]
            else:
                payload = json.loads(query)
                assert payload["result"]["structuredContent"]["count"] == 3
                assert "untrusted data" in history[0]["content"]
                yield "delta", "Three brake reports were found."

    class Router:
        async def run(self, *args, **kwargs):
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "action": "invoke",
                        "resource_id": "mcp:s/search",
                        "reason": "Search",
                    }
                )
            )

    async def run():
        events = [
            event
            async for event in build(Gateway(), Router(), "router", [], None)(
                "How many reports?"
            )
        ]
        output = next(e["value"] for e in events if e["type"] == "delta")
        assert "Orchestrator answer" in output and "Three brake reports" in output
        assert {
            "type": "references",
            "value": [{"url": "https://example.com/source"}],
        } in events

    asyncio.run(run())


def test_mcp_synthesis_failure_labels_original_result():
    class Gateway:
        async def discover(self):
            resources = [
                Resource("model", "router", "", "chat"),
                Resource("mcp", "search", "", "call", {"type": "object"}, "s"),
            ]
            return {r.id: r for r in resources}, []

        async def invoke(self, resource, arguments, query, history):
            if resource.kind == "model":
                raise GatewayError("unavailable")
            yield "delta", "original result"

    class Router:
        async def run(self, *args, **kwargs):
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "action": "invoke",
                        "resource_id": "mcp:s/search",
                        "reason": "Search",
                    }
                )
            )

    async def run():
        events = [
            event
            async for event in build(Gateway(), Router(), "router", [], None)("search")
        ]
        result = next(e["value"] for e in events if e["type"] == "delta")
        assert "MCP tool `search` result" in result
        assert "could not summarize" in result and "original result" in result

    asyncio.run(run())


def test_a2a_application_failure_is_not_reported_as_success(caplog):
    import logging

    class Gateway:
        async def discover(self):
            resources = [
                Resource("model", "router", "", "chat"),
                Resource("a2a", "agent", "", "a2a/agent"),
            ]
            return {r.id: r for r in resources}, []

        async def invoke(self, resource, arguments, query, history):
            yield "raw_result", {"analysis_status": "failed", "diagnostic": "private"}
            yield (
                "resource_error",
                {"error_code": "planner_failed", "fingerprint": "example"},
            )
            yield "delta", "The agent could not complete the request."

    class Router:
        async def run(self, *args, **kwargs):
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "action": "invoke",
                        "resource_id": "a2a:agent",
                        "reason": "Agent requested",
                    }
                )
            )

    async def run():
        return [
            event
            async for event in build(Gateway(), Router(), "router", [], None)(
                "question"
            )
        ]

    with caplog.at_level(logging.INFO, logger="app.orchestration"):
        events = asyncio.run(run())
    assert any(
        e.get("type") == "resource_error"
        and e["value"]["error_code"] == "planner_failed"
        for e in events
    )
    assert any(
        e.get("type") == "progress" and "application failure" in e["detail"]
        for e in events
    )
    assert "invocation.application_failed" in caplog.text
    assert '"outcome": "application_failure"' in caplog.text
    assert any(
        '"stage": "workflow.completed"' in record.message
        and '"outcome": "application_failure"' in record.message
        for record in caplog.records
    )
    assert "private" not in caplog.text
