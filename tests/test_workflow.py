import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from app.connectors.gateway import Gateway, GatewayError
from app.workflow import build


@pytest.mark.parametrize("kind", ["model", "mcp", "a2a", "clarify", "invalid"])
def test_gateway_turn(kind):
    calls = []
    paths = {
        p: {m: {}}
        for p, m in [
            ("/v1/models", "get"),
            ("/v1/chat/completions", "post"),
            ("/v1/agents", "get"),
            ("/a2a/{agent_id}", "post"),
            ("/a2a/{agent_id}/.well-known/agent-card.json", "get"),
            ("/mcp-rest/tools/list", "get"),
            ("/mcp-rest/tools/call", "post"),
        ]
    }

    def transport(req):
        p = req.url.path
        if req.method == "GET":
            data = {
                "/openapi.json": {"paths": paths},
                "/v1/models": {"data": [{"id": "reason"}]},
                "/v1/agents": [{"agent_id": "agent"}],
                "/a2a/agent/.well-known/agent-card.json": {"skills": []},
                "/mcp-rest/tools/list": {
                    "tools": [
                        {
                            "name": "search",
                            "mcp_info": {"server_id": "s"},
                            "annotations": {"readOnlyHint": True},
                            "inputSchema": {"type": "object", "required": ["q"]},
                        }
                    ]
                },
            }[p]
        else:
            calls.append(p)
            if kind == "model":
                return httpx.Response(
                    200,
                    text='data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n',
                )
            data = (
                {"content": [{"text": "ok"}], "sources": ["doc"]}
                if kind == "mcp"
                else {"result": {"parts": [{"text": "ok"}]}}
            )
        return httpx.Response(200, json=data)

    class Router:
        async def run(self, *args, **kwargs):
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "action": "clarify" if kind == "clarify" else "invoke",
                        "resource_id": {
                            "model": "model:reason",
                            "a2a": "a2a:agent",
                        }.get(kind, "mcp:s/search"),
                        "arguments": {"q": "x"} if kind == "mcp" else {},
                        "reason": "ok",
                    }
                )
            )

    async def run():
        async with httpx.AsyncClient(
            base_url="https://gateway", transport=httpx.MockTransport(transport)
        ) as http:
            graph = build(Gateway(http), Router(), "reason", [], None)
            return [event async for event in graph("hello")]

    if kind == "invalid":
        with pytest.raises(GatewayError):
            asyncio.run(run())
        assert not calls
    else:
        events = asyncio.run(run())
        assert len(calls) == int(kind != "clarify")
        assert {"type": "delta", "value": "ok"} in events
        assert any(e["type"] == "progress" for e in events)


def test_a2a_stream_includes_artifact_and_terminal_status():
    from app.connectors.gateway import Resource

    frames = [
        {"artifact": {"artifactId": "doc", "parts": [{"text": "Found it"}]}},
        {"status": {"state": "completed"}, "final": True},
    ]

    def transport(req):
        assert json.loads(req.content)["method"] == "message/stream"
        body = "".join(
            "data: " + json.dumps({"result": event}) + "\n\n" for event in frames
        )
        return httpx.Response(200, text=body)

    async def run():
        async with httpx.AsyncClient(
            base_url="https://gateway", transport=httpx.MockTransport(transport)
        ) as http:
            r = Resource(
                "a2a", "agent", "", "a2a/agent", stream_path="a2a/agent/message/stream"
            )
            return [e async for e in Gateway(http).invoke(r, {}, "query", [])]

    events = asyncio.run(run())
    assert ("delta", "Found it") in events
    assert ("references", [{"artifactId": "doc"}]) in events


def test_task_polling_is_bounded(monkeypatch):
    from app.connectors.gateway import GatewayError, Resource

    calls = []

    def transport(req):
        calls.append(json.loads(req.content)["method"])
        return httpx.Response(
            200, json={"result": {"id": "task", "status": {"state": "working"}}}
        )

    async def no_delay(_):
        pass

    monkeypatch.setattr(asyncio, "sleep", no_delay)

    async def run():
        async with httpx.AsyncClient(
            base_url="https://gateway", transport=httpx.MockTransport(transport)
        ) as http:
            r = Resource("a2a", "agent", "", "a2a/agent")
            return [e async for e in Gateway(http).invoke(r, {}, "query", [])]

    with pytest.raises(GatewayError):
        asyncio.run(run())
    assert calls == ["message/send"] + ["tasks/get"] * 20


def test_discovery_keeps_valid_tools_and_requires_explicit_approval():
    paths = {
        "/v1/models": {"get": {}},
        "/v1/chat/completions": {"post": {}},
        "/mcp-rest/tools/list": {"get": {}},
        "/mcp-rest/tools/call": {"post": {}},
    }
    tool = {
        "name": "azure_bing_search",
        "mcp_info": {"server_id": "bing"},
        "annotations": None,
        "inputSchema": {"type": "object"},
    }

    def transport(req):
        return httpx.Response(200, json={
            "/openapi.json": {"paths": paths},
            "/v1/models": {"data": [{"id": "router"}]},
            "/mcp-rest/tools/list": {"tools": [{"name": "broken"}, tool]},
        }[req.url.path])

    async def run(approved):
        async with httpx.AsyncClient(base_url="https://gateway", transport=httpx.MockTransport(transport)) as http:
            return await Gateway(http, approved).discover()

    resources, warnings = asyncio.run(run([]))
    assert "mcp:bing/azure_bing_search" not in resources
    assert any("without server ID" in warning for warning in warnings)
    resources, _ = asyncio.run(run(["bing/azure_bing_search"]))
    assert "mcp:bing/azure_bing_search" in resources
