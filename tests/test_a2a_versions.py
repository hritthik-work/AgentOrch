import asyncio
import json

import httpx
import pytest

from app.connectors.gateway import Gateway, GatewayError, Resource


@pytest.mark.parametrize(
    "card",
    [
        {"protocolVersion": "1.0", "name": "Agent", "skills": []},
        {
            "name": "Agent",
            "skills": [],
            "supportedInterfaces": [
                {
                    "protocolBinding": "JSONRPC",
                    "protocolVersion": "1.0",
                    "url": "https://untrusted.example/agent",
                }
            ],
        },
    ],
)
def test_a2a_v1_discovery_and_message_uses_gateway(card):
    requests = []
    paths = {
        "/v1/agents": {"get": {}},
        "/a2a/{agent_id}": {"post": {}},
        "/a2a/{agent_id}/.well-known/agent-card.json": {"get": {}},
    }

    def transport(req):
        requests.append(req)
        if req.method == "GET":
            return httpx.Response(
                200,
                json={
                    "/openapi.json": {"paths": paths},
                    "/v1/agents": [{"agent_id": "agent"}],
                    "/a2a/agent/.well-known/agent-card.json": card,
                }[req.url.path],
            )
        assert req.url.host == "gateway"
        assert req.headers["a2a-version"] == "1.0"
        body = json.loads(req.content)
        assert body["method"] == "SendMessage"
        assert body["params"]["message"]["role"] == "ROLE_USER"
        assert body["params"]["message"]["parts"] == [{"text": "hello"}]
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body["id"],
                "result": {
                    "message": {"role": "ROLE_AGENT", "parts": [{"text": "answer"}]}
                },
            },
        )

    async def run():
        async with httpx.AsyncClient(
            base_url="https://gateway", transport=httpx.MockTransport(transport)
        ) as client:
            gateway = Gateway(client)
            resources, _ = await gateway.discover()
            resource = resources["a2a:agent"]
            assert resource.protocol_version == "1.0"
            return [event async for event in gateway.invoke(resource, {}, "hello", [])]

    assert ("delta", "answer") in asyncio.run(run())


def test_a2a_v1_task_poll_and_terminal_failure(monkeypatch):
    calls = []
    state = {"value": "TASK_STATE_COMPLETED"}

    async def no_delay(_):
        pass

    monkeypatch.setattr(asyncio, "sleep", no_delay)

    def transport(req):
        body = json.loads(req.content)
        calls.append(body["method"])
        if body["method"] == "SendMessage":
            result = {
                "task": {"id": "task1", "status": {"state": "TASK_STATE_WORKING"}}
            }
        else:
            result = {
                "id": "task1",
                "status": {"state": state["value"]},
                "artifacts": [{"artifactId": "result", "parts": [{"text": "done"}]}],
            }
        return httpx.Response(200, json={"result": result})

    async def run():
        async with httpx.AsyncClient(
            base_url="https://gateway", transport=httpx.MockTransport(transport)
        ) as client:
            resource = Resource("a2a", "agent", "", "a2a/agent", protocol_version="1.0")
            return [
                event
                async for event in Gateway(client).invoke(resource, {}, "hello", [])
            ]

    assert ("delta", "done") in asyncio.run(run())
    assert calls == ["SendMessage", "GetTask"]
    calls.clear()
    state["value"] = "TASK_STATE_FAILED"
    with pytest.raises(GatewayError, match="did not complete"):
        asyncio.run(run())


def test_a2a_v1_does_not_retry_or_use_v03_on_rpc_error():
    calls = []

    def transport(req):
        calls.append(json.loads(req.content)["method"])
        return httpx.Response(
            200, json={"error": {"code": -32601, "message": "method not found"}}
        )

    async def run():
        async with httpx.AsyncClient(
            base_url="https://gateway", transport=httpx.MockTransport(transport)
        ) as client:
            return [
                event
                async for event in Gateway(client).invoke(
                    Resource("a2a", "agent", "", "a2a/agent", protocol_version="1.0"),
                    {},
                    "hello",
                    [],
                )
            ]

    with pytest.raises(GatewayError, match="-32601"):
        asyncio.run(run())
    assert calls == ["SendMessage"]


@pytest.mark.parametrize(
    "card",
    [
        {"protocolVersion": "1.1", "name": "Future"},
        {
            "name": "REST only",
            "supportedInterfaces": [
                {
                    "protocolBinding": "HTTP+JSON",
                    "protocolVersion": "1.0",
                    "url": "https://untrusted.example",
                }
            ],
        },
    ],
)
def test_unsupported_agent_interfaces_are_reported(card):
    paths = {
        "/v1/agents": {"get": {}},
        "/a2a/{agent_id}": {"post": {}},
        "/a2a/{agent_id}/.well-known/agent-card.json": {"get": {}},
    }

    def transport(req):
        return httpx.Response(
            200,
            json={
                "/openapi.json": {"paths": paths},
                "/v1/agents": [{"agent_id": "agent"}],
                "/a2a/agent/.well-known/agent-card.json": card,
            }[req.url.path],
        )

    async def run():
        async with httpx.AsyncClient(
            base_url="https://gateway", transport=httpx.MockTransport(transport)
        ) as client:
            resources, warnings = await Gateway(client).discover()
            assert "a2a:agent" not in resources
            assert any(
                "agent" in warning and "unsupported" in warning for warning in warnings
            )

    asyncio.run(run())


def test_completed_a2a_task_with_failed_analysis_is_reported_as_failure():
    payload = {
        "status": "completed",
        "analysis_status": "failed",
        "error_code": "planner_failed",
        "summary": "The schedule analysis could not complete.",
        "diagnostic": {
            "failure_fingerprint": "sample123",
            "failure_trace": ["private.py:12"],
        },
    }

    def transport(req):
        return httpx.Response(
            200,
            json={
                "result": {
                    "task": {
                        "status": {"state": "TASK_STATE_COMPLETED"},
                        "artifacts": [
                            {
                                "artifactId": "internal-artifact",
                                "parts": [{"text": json.dumps(payload)}],
                            }
                        ],
                    }
                }
            },
        )

    async def run():
        async with httpx.AsyncClient(
            base_url="https://gateway", transport=httpx.MockTransport(transport)
        ) as client:
            return [
                event
                async for event in Gateway(client).invoke(
                    Resource("a2a", "agent", "", "a2a/agent", protocol_version="1.0"),
                    {},
                    "question",
                    [],
                )
            ]

    events = asyncio.run(run())
    assert (
        "resource_error",
        {"error_code": "planner_failed", "fingerprint": "sample123"},
    ) in events
    message = next(value for kind, value in events if kind == "delta")
    assert (
        "could not complete" in message
        and "planner_failed" in message
        and "sample123" in message
    )
    assert "private.py" not in message and "internal-artifact" not in message
    assert not any(kind == "references" for kind, _ in events)


def test_a2a_success_containing_failure_word_remains_normal():
    from app.connectors.gateway import a2a_application_failure

    assert (
        a2a_application_failure(
            {
                "artifacts": [
                    {
                        "parts": [
                            {
                                "text": json.dumps(
                                    {
                                        "analysis_status": "completed",
                                        "summary": "No failed tests",
                                    }
                                )
                            }
                        ]
                    }
                ]
            }
        )
        is None
    )
