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
            if p == "/v1/chat/completions":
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
        assert len(calls) == (2 if kind == "mcp" else int(kind != "clarify"))
        if kind == "mcp":
            assert any(
                e.get("type") == "delta"
                and "Orchestrator answer" in e["value"]
                and "ok" in e["value"]
                for e in events
            )
            assert {"type": "references", "value": ["doc"]} in events
        else:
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


def test_discovery_keeps_unannotated_tools_and_skips_bad_records():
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
        return httpx.Response(
            200,
            json={
                "/openapi.json": {"paths": paths},
                "/v1/models": {"data": [{"id": "router"}]},
                "/mcp-rest/tools/list": {"tools": [{"name": "broken"}, tool]},
            }[req.url.path],
        )

    async def run(approved):
        async with httpx.AsyncClient(
            base_url="https://gateway", transport=httpx.MockTransport(transport)
        ) as http:
            return await Gateway(http, approved).discover()

    resources, warnings = asyncio.run(run([]))
    assert "mcp:bing/azure_bing_search" in resources
    assert any("without server ID" in warning for warning in warnings)
    resources, _ = asyncio.run(run(["bing/azure_bing_search"]))
    assert "mcp:bing/azure_bing_search" in resources


def test_discovery_reports_specific_missing_or_forbidden_operations():
    paths = {
        "/v1/models": {"get": {}},
        "/v1/chat/completions": {"post": {}},
        "/mcp-rest/tools/list": {"get": {}},
        "/mcp-rest/tools/call": {"post": {}},
    }

    def transport(req):
        if req.url.path == "/openapi.json":
            return httpx.Response(200, json={"paths": paths})
        if req.url.path == "/v1/models":
            return httpx.Response(
                403, json={"error": {"message": "sensitive server detail"}}
            )
        return httpx.Response(
            200,
            json={
                "tools": [
                    {
                        "name": "unsafe",
                        "mcp_info": {"server_id": "s"},
                        "inputSchema": {},
                        "annotations": {"readOnlyHint": False},
                    }
                ]
            },
        )

    async def run():
        async with httpx.AsyncClient(
            base_url="https://gateway", transport=httpx.MockTransport(transport)
        ) as http:
            _, warnings = await Gateway(http).discover()
            assert any("GET v1/models returned HTTP 403" in w for w in warnings)
            assert any("GET /v1/agents" in w for w in warnings)
            assert any(
                "1 MCP tools excluded by read-only policy" in w for w in warnings
            )
            assert "sensitive server detail" not in str(warnings)

    asyncio.run(run())


def test_unannotated_tools_eligible_but_destructive_always_excluded():
    paths = {
        "/v1/models": {"get": {}},
        "/v1/chat/completions": {"post": {}},
        "/mcp-rest/tools/list": {"get": {}},
        "/mcp-rest/tools/call": {"post": {}},
    }

    def tool(name, annotations):
        return {
            "name": name,
            "server_id": "s",
            "annotations": annotations,
            "inputSchema": {"type": "object"},
        }

    def transport(req):
        return httpx.Response(
            200,
            json={
                "/openapi.json": {"paths": paths},
                "/v1/models": {"data": [{"id": "router"}]},
                "/mcp-rest/tools/list": {
                    "tools": [
                        tool("bing", None),
                        tool("sinequa", {}),
                        tool("destructive", {"destructiveHint": True}),
                        tool("not_readonly", {"readOnlyHint": False}),
                        tool("invalid", {"readOnlyHint": "false"}),
                    ]
                },
            }[req.url.path],
        )

    async def run():
        async with httpx.AsyncClient(
            base_url="https://gateway", transport=httpx.MockTransport(transport)
        ) as client:
            resources, warnings = await Gateway(client, ["s/destructive"]).discover()
            assert "mcp:s/bing" in resources and "mcp:s/sinequa" in resources
            assert (
                "mcp:s/destructive" not in resources
                and "mcp:s/not_readonly" not in resources
                and "mcp:s/invalid" not in resources
            )
            assert any(
                "s/destructive" in warning and "destructive_hint" in warning
                for warning in warnings
            )

    asyncio.run(run())
