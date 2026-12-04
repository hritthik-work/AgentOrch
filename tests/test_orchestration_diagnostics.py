import asyncio
import json
import logging
from types import SimpleNamespace

import httpx

from app.connectors.gateway import Gateway
from app.orchestration.diagnostics import logger
from app.workflow import build


def test_sinequa_eligibility_context_and_decision_logs(caplog, monkeypatch):
    monkeypatch.delenv("ORCH_LOG_CONTENT", raising=False)
    paths = {
        "/v1/models": {"get": {}},
        "/v1/chat/completions": {"post": {}},
        "/mcp-rest/tools/list": {"get": {}},
        "/mcp-rest/tools/call": {"post": {}},
    }

    def transport(request):
        data = {
            "/openapi.json": {"paths": paths},
            "/v1/models": {"data": [{"id": "router"}]},
            "/mcp-rest/tools/list": {
                "tools": [
                    {
                        "name": "search_documents_globalsearch",
                        "mcp_info": {"server_id": "s", "server_name": "Sinequa_MCP"},
                        "annotations": None,
                        "inputSchema": {"type": "object"},
                    }
                ]
            },
        }
        return httpx.Response(200, json=data[request.url.path])

    class Router:
        async def run(self, prompt, **kwargs):
            candidates = json.loads(prompt)["resources"]
            tool = next(r for r in candidates if r["kind"] == "mcp")
            assert tool["server_name"] == "Sinequa_MCP"
            return SimpleNamespace(
                text=json.dumps({"action": "clarify", "reason": "secret explanation"})
            )

    async def run():
        async with httpx.AsyncClient(
            base_url="https://gateway", transport=httpx.MockTransport(transport)
        ) as client:
            gateway = Gateway(client)
            resources, _ = await gateway.discover()
            assert "mcp:s/search_documents_globalsearch" not in resources
            gateway.approved.add("s/search_documents_globalsearch")
            return [
                event
                async for event in build(gateway, Router(), "router", [], None)(
                    "secret question"
                )
            ]

    with caplog.at_level(logging.INFO, logger=logger.name):
        events = asyncio.run(run())
    records = [
        json.loads(record.message.removeprefix("orchestration "))
        for record in caplog.records
        if record.name == logger.name
    ]
    assert any(
        r["stage"] == "discovery.tool_excluded"
        and r["reason"] == "missing_read_only_approval"
        for r in records
    )
    decision = next(r for r in records if r["stage"] == "routing.decision")
    assert decision["action"] == "clarify" and decision["workflow_id"]
    assert any(
        r["stage"] == "response.clarify" and r["workflow_id"] == decision["workflow_id"]
        for r in records
    )
    assert (
        "secret question" not in caplog.text and "secret explanation" not in caplog.text
    )
    assert any(e.get("type") == "delta" for e in events)


def test_sensitive_logging_is_opt_in(caplog, monkeypatch):
    from app.orchestration import diagnostics

    monkeypatch.setenv("ORCH_LOG_CONTENT", "true")
    with caplog.at_level(logging.INFO, logger=logger.name):
        diagnostics.event("test", sensitive={"query": "sample question"})
    assert "sample question" in caplog.text


def test_sinequa_search_can_be_routed_when_explicitly_allowed():
    paths = {
        "/v1/models": {"get": {}},
        "/v1/chat/completions": {"post": {}},
        "/mcp-rest/tools/list": {"get": {}},
        "/mcp-rest/tools/call": {"post": {}},
    }
    calls = []

    def transport(req):
        if req.method == "GET":
            data = {
                "/openapi.json": {"paths": paths},
                "/v1/models": {"data": [{"id": "router"}]},
                "/mcp-rest/tools/list": {
                    "tools": [
                        {
                            "name": "search_documents_globalsearch",
                            "mcp_info": {
                                "server_id": "s",
                                "server_name": "Sinequa_MCP",
                            },
                            "annotations": None,
                            "inputSchema": {
                                "type": "object",
                                "properties": {"query": {"type": "string"}},
                                "required": ["query"],
                            },
                        }
                    ]
                },
            }
            return httpx.Response(200, json=data[req.url.path])
        calls.append((req.url.path, json.loads(req.content)))
        if req.url.path == "/mcp-rest/tools/call":
            return httpx.Response(
                200,
                json={
                    "content": [{"text": "Found a matching document"}],
                    "sources": ["document"],
                },
            )
        return httpx.Response(
            200,
            text='data: {"choices":[{"delta":{"content":"I found a matching document."}}]}\n\ndata: [DONE]\n\n',
        )

    class Router:
        async def run(self, prompt, **kwargs):
            tools = [r for r in json.loads(prompt)["resources"] if r["kind"] == "mcp"]
            assert tools[0]["server_name"] == "Sinequa_MCP"
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "action": "invoke",
                        "resource_id": tools[0]["id"],
                        "arguments": {"query": "example"},
                        "reason": "Search Sinequa",
                    }
                )
            )

    async def run():
        async with httpx.AsyncClient(
            base_url="https://gateway", transport=httpx.MockTransport(transport)
        ) as client:
            gateway = Gateway(client, ["s/search_documents_globalsearch"])
            return [
                event
                async for event in build(gateway, Router(), "router", [], None)(
                    "Search Sinequa for example"
                )
            ]

    events = asyncio.run(run())
    assert calls[0] == (
        "/mcp-rest/tools/call",
        {
            "server_id": "s",
            "name": "search_documents_globalsearch",
            "arguments": {"query": "example"},
        },
    )
    assert any(
        e.get("type") == "delta" and "matching document" in e["value"] for e in events
    )
    assert {"type": "references", "value": ["document"]} in events
