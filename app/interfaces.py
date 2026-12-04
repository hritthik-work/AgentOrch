"""Read-only gateway catalog and OpenAI-compatible text completions."""

import asyncio
import json
import time
from typing import Literal
from urllib.parse import quote
from uuid import uuid4

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator

from .connectors.gateway import GatewayError
from .connectors.langfuse import content, observation, report
from .orchestration import diagnostics
from .workflow import build

router = APIRouter()
MODEL = "enterprise-orchestrator"
Kind = Literal["models", "agents", "mcp-servers", "mcp-tools"]
CATALOG = {
    "models": (("/v1/models", "/models"), "data", ("id", "description", "owned_by")),
    "agents": (("/v1/agents",), "data", ("agent_id", "agent_name", "description")),
    "mcp-servers": (
        ("/v1/mcp/server",),
        "data",
        ("server_id", "server_name", "alias", "description"),
    ),
    "mcp-tools": (
        ("/mcp-rest/tools/list",),
        "tools",
        ("name", "description", "inputSchema", "annotations"),
    ),
}


@router.get("/registry", tags=["Gateway discovery"])
async def registry_snapshot(request: Request):
    """Inspect the latest eligible registry snapshot without triggering refresh."""
    registry = getattr(request.app.state.gateway, "registry", None)
    if registry is None:
        raise HTTPException(503, "Registry unavailable")
    snapshot = registry.snapshot
    return {
        "resources": [resource.candidate() for resource in snapshot.resources.values()],
        "warnings": list(snapshot.warnings),
    }


async def inventory(request, categories):
    gateway = request.app.state.gateway
    try:
        paths = (await gateway.request("GET", "openapi.json"))["paths"]
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        diagnostic = (
            exc.diagnostic if isinstance(exc, GatewayError) else type(exc).__name__
        )
        raise HTTPException(
            502, f"Gateway OpenAPI unavailable ({diagnostic or type(exc).__name__})"
        ) from exc

    def endpoint(*choices):
        return next((p.lstrip("/") for p in choices if "get" in paths.get(p, {})), None)

    async def category(kind):
        choices, key, fields = CATALOG[kind]
        route = endpoint(*choices)
        result = {"items": [], "warnings": []}
        if not route:
            result["warnings"].append("Listing operation unavailable")
            return result
        try:
            data = await gateway.request("GET", route)
            for item in data if isinstance(data, list) else data[key]:
                record = {k: item[k] for k in fields if k in item}
                if kind == "mcp-tools":
                    info = item.get("mcp_info") or {}
                    record.update(
                        {k: info[k] for k in ("server_id", "server_name") if k in info}
                    )
                if kind == "agents":
                    agent = item.get("agent_id") or item.get("agent_name")
                    template = endpoint(
                        "/a2a/{agent_id}/.well-known/agent-card.json",
                        "/a2a/{agent_id}/.well-known/agent.json",
                    )
                    if (
                        template
                        and agent
                        and agent not in (".", "..")
                        and "/" not in agent
                    ):
                        try:
                            card = await gateway.request(
                                "GET",
                                template.replace("{agent_id}", quote(agent, safe="")),
                            )
                            record["card"] = {
                                k: card[k]
                                for k in (
                                    "name",
                                    "description",
                                    "skills",
                                    "capabilities",
                                    "protocolVersion",
                                    "supportedInterfaces",
                                )
                                if k in card
                            }
                        except (ValueError, httpx.HTTPError):
                            result["warnings"].append(f"Card unavailable for {agent}")
                    else:
                        result["warnings"].append(f"Card unavailable for {agent}")
                result["items"].append(record)
        except (KeyError, TypeError, httpx.HTTPError, ValueError) as exc:
            diagnostic = (
                exc.diagnostic if isinstance(exc, GatewayError) else type(exc).__name__
            )
            result["warnings"].append(
                f"Gateway listing unavailable ({diagnostic or type(exc).__name__})"
            )
        return result

    return dict(
        zip(categories, await asyncio.gather(*(category(k) for k in categories)))
    )


@router.get("/discovery", tags=["Gateway discovery"])
async def discover_all(request: Request):
    """List visible models, agents and cards, MCP servers and tools."""
    return await inventory(request, tuple(CATALOG))


@router.get("/discovery/{kind}", tags=["Gateway discovery"])
async def discover_category(kind: Kind, request: Request):
    """Inspect a single gateway resource category, including non-routable entries."""
    return (await inventory(request, (kind,)))[kind]


@router.get("/v1/models", tags=["Model API"])
async def models():
    return {
        "object": "list",
        "data": [
            {"id": MODEL, "object": "model", "created": 0, "owned_by": "agentorch"}
        ],
    }


class Message(BaseModel):
    role: Literal["user", "assistant", "system", "developer"]
    content: str


class Completion(BaseModel):
    model: str
    messages: list[Message] = Field(min_length=1)
    stream: bool = False

    @model_validator(mode="after")
    def check_prompt(self):
        if self.messages[-1].role != "user" or not self.messages[-1].content.strip():
            raise ValueError("End messages with a nonempty user prompt")
        return self


@router.post("/v1/chat/completions", tags=["Model API"])
async def completions(body: Completion, request: Request):
    """Run the orchestrator with caller-supplied text history. Set stream for SSE."""
    if body.model != MODEL:
        raise HTTPException(404, "Unknown model")
    state = request.app.state
    base = {
        "id": "chatcmpl-" + uuid4().hex,
        "model": MODEL,
        "created": int(time.time()),
    }

    async def pieces():
        history = [m.model_dump() for m in body.messages[:-1]]
        refs = []
        answered = False
        answer = []
        resource_error = False
        async with asyncio.timeout(120):
            with (
                diagnostics.execution(base["id"]),
                observation(
                    state.trace,
                    "chat.completions",
                    input=content(
                        {"messages": [m.model_dump() for m in body.messages]}
                    ),
                ) as root,
            ):
                run = build(state.gateway, state.router, state.model, history, root)
                async for event in run(body.messages[-1].content):
                    if event["type"] == "delta" and event["value"]:
                        answered = True
                        answer.append(event["value"])
                        yield event["value"]
                    elif event["type"] == "references":
                        refs.extend(r for r in event["value"] if r not in refs)
                    elif event["type"] == "resource_error":
                        resource_error = True
                if not answered:
                    raise ValueError("Empty response")
                if root:
                    report(
                        root.update,
                        level="ERROR" if resource_error else "DEFAULT",
                        status_message="Downstream agent reported an application failure"
                        if resource_error
                        else None,
                        output=content({"answer": "".join(answer), "references": refs}),
                    )
                if refs:
                    yield "\n\nReferences\n" + "\n".join(
                        "- "
                        + (
                            r
                            if isinstance(r, str)
                            else json.dumps(r, ensure_ascii=False)
                        )
                        for r in refs
                    )

    def chunk(delta, finish=None):
        return (
            "data: "
            + json.dumps(
                {
                    **base,
                    "object": "chat.completion.chunk",
                    "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
                }
            )
            + "\n\n"
        )

    if body.stream:

        async def stream():
            yield chunk({"role": "assistant"})
            try:
                async for text in pieces():
                    yield chunk({"content": text})
                yield chunk({}, "stop")
            except Exception:  # noqa: BLE001 - terminate failed SSE streams
                yield 'data: {"error":{"message":"Workflow execution failed","type":"server_error"}}\n\n'
            yield "data: [DONE]\n\n"

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
    try:
        text = "".join([piece async for piece in pieces()])
    except Exception as exc:
        raise HTTPException(502, "Workflow execution failed") from exc
    return {
        **base,
        "object": "chat.completion",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": text},
                "finish_reason": "stop",
            }
        ],
    }
