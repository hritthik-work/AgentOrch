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
        assert {"type": "delta", "value": "found policy"} in events
        assert gateway.calls[0][0] == "mcp:s/search"
        gateway.available = False
        with pytest.raises(GatewayError):
            _ = [event async for event in workflow("What is the limit?")]
        assert len(gateway.calls) == 1

    asyncio.run(run())
