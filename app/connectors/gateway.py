"""Gateway discovery and single-resource execution. All paths are gateway relative."""

import asyncio
import json
from dataclasses import dataclass, field
from urllib.parse import quote
from uuid import uuid4

import httpx

from app.orchestration import diagnostics


class GatewayError(ValueError):
    def __init__(self, message, *, diagnostic=None):
        super().__init__(message)
        self.diagnostic = diagnostic


@dataclass
class Resource:
    kind: str
    name: str
    description: str
    path: str
    schema: dict = field(default_factory=dict)
    server: str = ""
    stream_path: str = ""
    server_name: str = ""

    @property
    def id(self):
        return f"{self.kind}:{self.server + '/' if self.server else ''}{self.name}"

    def candidate(self):
        return {
            "id": self.id,
            "kind": self.kind,
            "name": self.name,
            "server_id": self.server or None,
            "server_name": self.server_name or None,
            "description": self.description,
            "input_schema": self.schema,
        }


def normalize(value):
    """Collect user-visible text and references, including structured search results."""
    texts, refs = [], []

    def visit(node):
        if isinstance(node, list):
            for item in node:
                visit(item)
        elif isinstance(node, dict):
            for key in ("citations", "references", "sources", "annotations"):
                items = node.get(key) or []
                refs.extend(items if isinstance(items, list) else [items])
            if any(node.get(k) for k in ("url", "uri", "document_id", "artifactId")):
                refs.append(
                    {
                        k: node[k]
                        for k in (
                            "title",
                            "name",
                            "url",
                            "uri",
                            "document_id",
                            "artifactId",
                        )
                        if node.get(k)
                    }
                )
            for key, child in node.items():
                if key == "text" and isinstance(child, str):
                    try:
                        embedded = json.loads(child)
                    except ValueError:
                        embedded = None
                    if isinstance(embedded, (list, dict)):
                        before = len(texts)
                        visit(embedded)
                        if before == len(texts):
                            texts.append(child)
                    else:
                        texts.append(child)
                elif key not in (
                    "citations",
                    "references",
                    "sources",
                    "annotations",
                    "history",
                ):
                    visit(child)

    visit(value)
    return "\n\n".join(texts) or json.dumps(value, ensure_ascii=False), list(
        dict.fromkeys(json.dumps(r, ensure_ascii=False) for r in refs)
    )


def metrics(usage=None, cost=None):
    counts = {}
    for src, dest in (
        ("prompt_tokens", "input"),
        ("completion_tokens", "output"),
        ("total_tokens", "total"),
        ("input_token_count", "input"),
        ("output_token_count", "output"),
        ("total_token_count", "total"),
    ):
        if isinstance((usage or {}).get(src), int):
            counts[dest] = usage[src]
    return {
        "usage_details": counts or None,
        "cost_details": {"total": float(cost)} if cost is not None else None,
    }


class Gateway:
    def __init__(self, client, approved=()):
        self.client = client
        self.approved = {item.strip() for item in approved if item.strip()}

    async def request(self, method, path, **kwargs):
        try:
            response = await self.client.request(method, path, **kwargs)
        except httpx.RequestError as exc:
            diagnostic = f"{method} {path} failed ({type(exc).__name__})"
            raise GatewayError(
                f"Gateway request {diagnostic}", diagnostic=diagnostic
            ) from exc
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            detail = ""
            try:
                body = response.json()
                if isinstance(body, dict):
                    detail = body.get("message") or body.get("error") or ""
                    if isinstance(detail, dict):
                        detail = detail.get("message") or detail.get("detail") or ""
                    if not detail and isinstance(body.get("detail"), dict):
                        detail = body["detail"].get("message") or ""
                    elif not detail:
                        detail = body.get("detail") or ""
            except (ValueError, TypeError):
                pass
            suffix = f": {str(detail)[:400]}" if detail else ""
            raise GatewayError(
                f"Gateway {method} {path} returned HTTP {response.status_code}{suffix}",
                diagnostic=f"{method} {path} returned HTTP {response.status_code}",
            ) from exc
        try:
            return response.json()
        except ValueError as exc:
            raise GatewayError(
                f"Gateway {method} {path} returned invalid JSON",
                diagnostic=f"{method} {path} returned invalid JSON",
            ) from exc

    async def discover(self):
        try:
            paths = (await self.request("GET", "openapi.json"))["paths"]
            if not isinstance(paths, dict):
                raise TypeError("paths is not an object")
        except (KeyError, TypeError) as exc:
            raise GatewayError(
                "Gateway OpenAPI document has no valid paths object"
            ) from exc

        def path(method, *choices):
            for choice in choices:
                if method in paths.get(choice, {}):
                    return choice.lstrip("/")
            raise GatewayError(
                "Operation missing from gateway specification",
                diagnostic=f"OpenAPI is missing {method.upper()} {' or '.join(choices)}",
            )

        async def models():
            endpoint = path("post", "/v1/chat/completions", "/chat/completions")
            data = await self.request("GET", path("get", "/v1/models", "/models"))
            records = data if isinstance(data, list) else data["data"]
            found = []
            for m in records:
                if (
                    not isinstance(m, dict)
                    or not isinstance(m.get("id"), str)
                    or not m["id"]
                ):
                    warnings.append("Skipped malformed model record")
                    continue
                if m["id"] != "enterprise-orchestrator":
                    found.append(
                        Resource(
                            "model", m["id"], m.get("description") or m["id"], endpoint
                        )
                    )
            return found

        warnings = []

        async def tools():
            endpoint = path("post", "/mcp-rest/tools/call")
            data = await self.request("GET", path("get", "/mcp-rest/tools/list"))
            found = []
            excluded = {"policy": 0, "schema": 0}
            for t in data["tools"]:
                if not isinstance(t, dict):
                    warnings.append("Skipped malformed MCP tool record")
                    continue
                info = t.get("mcp_info") or {}
                server = (
                    info.get("server_id") if isinstance(info, dict) else None
                ) or t.get("server_id")
                name = t.get("name")
                if (
                    not isinstance(server, str)
                    or not server
                    or not isinstance(name, str)
                    or not name
                ):
                    warnings.append("Skipped MCP tool without server ID or name")
                    continue
                hints = t.get("annotations") or {}
                if not isinstance(hints, dict):
                    diagnostics.event(
                        "discovery.tool_excluded",
                        resource=f"mcp:{server}/{name}",
                        reason="invalid_annotations",
                    )
                    warnings.append(
                        f"Skipped MCP tool with invalid annotations: {server}/{name}"
                    )
                    continue
                if hints.get("destructiveHint") or not (
                    hints.get("readOnlyHint") is True
                    or f"{server}/{name}" in self.approved
                ):
                    diagnostics.event(
                        "discovery.tool_excluded",
                        resource=f"mcp:{server}/{name}",
                        reason="destructive_hint"
                        if hints.get("destructiveHint")
                        else "missing_read_only_approval",
                    )
                    excluded["policy"] += 1
                    continue
                if isinstance(t.get("inputSchema"), dict):
                    found.append(
                        Resource(
                            "mcp",
                            name,
                            t.get("description", ""),
                            endpoint,
                            t["inputSchema"],
                            server,
                            server_name=(
                                info.get("server_name")
                                if isinstance(info, dict)
                                else None
                            )
                            or t.get("server_name")
                            or "",
                        )
                    )
                else:
                    diagnostics.event(
                        "discovery.tool_excluded",
                        resource=f"mcp:{server}/{name}",
                        reason="missing_input_schema",
                    )
                    excluded["schema"] += 1
            if excluded["policy"]:
                warnings.append(
                    f"{excluded['policy']} MCP tools excluded by read-only policy"
                )
            if excluded["schema"]:
                warnings.append(
                    f"{excluded['schema']} MCP tools excluded because input schemas are missing"
                )
            return found

        async def agents():
            records = await self.request("GET", path("get", "/v1/agents"))
            found = []
            for a in records if isinstance(records, list) else records["data"]:
                if not isinstance(a, dict):
                    warnings.append("Skipped malformed agent record")
                    continue
                name = a.get("agent_id") or a.get("agent_name")
                if not isinstance(name, str) or not name:
                    warnings.append("Skipped agent without ID or name")
                    continue
                if name in (".", "..") or "/" in name:
                    continue
                token = quote(name, safe="")
                endpoint = path("post", "/a2a/{agent_id}").replace("{agent_id}", token)
                card_path = path(
                    "get",
                    "/a2a/{agent_id}/.well-known/agent-card.json",
                    "/a2a/{agent_id}/.well-known/agent.json",
                )
                try:
                    card = await self.request(
                        "GET", card_path.replace("{agent_id}", token)
                    )
                    if not str(card.get("protocolVersion", "0.3")).startswith(
                        ("0.2", "0.3")
                    ):
                        diagnostics.event(
                            "discovery.agent_excluded",
                            resource=f"a2a:{name}",
                            reason="unsupported_protocol_version",
                            protocol_version=str(card.get("protocolVersion")),
                        )
                        raise GatewayError("Unsupported A2A version")
                    stream_path = ""
                    if (card.get("capabilities") or {}).get(
                        "streaming"
                    ) and "post" in paths.get("/a2a/{agent_id}/message/stream", {}):
                        stream_path = f"a2a/{token}/message/stream"
                    found.append(
                        Resource(
                            "a2a",
                            name,
                            json.dumps(
                                [
                                    card.get("name"),
                                    card.get("description"),
                                    card.get("skills", []),
                                ]
                            ),
                            endpoint,
                            stream_path=stream_path,
                        )
                    )
                except (httpx.HTTPError, ValueError):
                    warnings.append(f"Agent Card unavailable or unsupported: {name}")
            return found

        inventory = {}
        for kind, result in zip(
            ("models", "MCP tools", "agents"),
            await asyncio.gather(models(), tools(), agents(), return_exceptions=True),
        ):
            if isinstance(result, Exception):
                diagnostic = (
                    result.diagnostic if isinstance(result, GatewayError) else None
                )
                warnings.append(
                    f"{kind} discovery unavailable: {diagnostic or type(result).__name__}"
                )
                diagnostics.event(
                    "discovery.category_failed",
                    category=kind,
                    diagnostic=diagnostic or type(result).__name__,
                )
            else:
                inventory.update((r.id, r) for r in result)
                diagnostics.event(
                    "discovery.category_completed",
                    category=kind,
                    eligible_count=len(result),
                )
        return inventory, warnings

    async def invoke(self, resource, arguments, query, history):
        if resource.kind == "model":
            body = {
                "model": resource.name,
                "messages": [*history, {"role": "user", "content": query}],
                "stream": True,
                "stream_options": {"include_usage": True},
            }
            async with self.client.stream("POST", resource.path, json=body) as response:
                response.raise_for_status()
                usage = None
                finished = False
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        finished = True
                        break
                    chunk = json.loads(data)
                    if chunk.get("error"):
                        raise GatewayError("Gateway stream failed")
                    usage = chunk.get("usage") or usage
                    for choice in chunk.get("choices", []):
                        delta = choice.get("delta") or {}
                        if delta.get("content"):
                            yield "delta", delta["content"]
                        for part in (delta, choice, chunk):
                            _, refs = normalize(part)
                            if refs:
                                yield "references", [json.loads(r) for r in refs]
                if not finished:
                    raise GatewayError("Gateway stream ended early")
                yield (
                    "metrics",
                    metrics(usage, response.headers.get("x-litellm-response-cost")),
                )
            return
        if resource.kind == "mcp":
            result = await self.request(
                "POST",
                resource.path,
                json={
                    "server_id": resource.server,
                    "name": resource.name,
                    "arguments": arguments,
                },
            )
            if result.get("isError") or result.get("error"):
                details = result.get("error")
                if not details:
                    details = " ".join(
                        part.get("text", "")
                        for part in result.get("content", [])
                        if isinstance(part, dict)
                    )
                raise GatewayError(
                    f"MCP tool {resource.id} failed: {str(details or 'unspecified tool error')[:400]}"
                )
            yield "raw_result", result
        else:

            async def rpc(method, params):
                data = await self.request(
                    "POST",
                    resource.path,
                    json={
                        "jsonrpc": "2.0",
                        "id": str(uuid4()),
                        "method": method,
                        "params": params,
                    },
                )
                if "error" in data:
                    raise GatewayError("A2A request failed")
                return data["result"]

            params = {
                "message": {
                    "role": "user",
                    "kind": "message",
                    "messageId": str(uuid4()),
                    "parts": [{"kind": "text", "text": query}],
                }
            }
            if resource.stream_path:
                body = {
                    "jsonrpc": "2.0",
                    "id": str(uuid4()),
                    "method": "message/stream",
                    "params": params,
                }
                terminal = False
                async with self.client.stream(
                    "POST", resource.stream_path, json=body
                ) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        frame = json.loads(line[5:])
                        if "error" in frame:
                            error = frame["error"]
                            message = (
                                error.get("message", "request failed")
                                if isinstance(error, dict)
                                else str(error)
                            )
                            raise GatewayError(f"A2A stream failed: {message[:400]}")
                        event = frame["result"]
                        status = event.get("status") or {}
                        state = status.get("state")
                        if state in ("failed", "rejected", "canceled", "auth-required"):
                            raise GatewayError("A2A task did not complete")
                        terminal |= (
                            state in ("completed", "input-required")
                            or event.get("kind") == "message"
                        )
                        payload = (
                            event.get("artifact")
                            or event.get("artifacts")
                            or status.get("message")
                        )
                        if event.get("parts"):
                            payload = event
                        if payload:
                            text, refs = normalize(payload)
                            yield "delta", text
                            yield "references", [json.loads(r) for r in refs]
                    if not terminal:
                        raise GatewayError("A2A stream ended before completion")
                    yield (
                        "metrics",
                        metrics(cost=response.headers.get("x-litellm-response-cost")),
                    )
                return
            result = await rpc("message/send", params)
            for _ in range(20):
                state = result.get("status", {}).get("state")
                if state not in ("submitted", "working"):
                    break
                await asyncio.sleep(1)
                result = await rpc("tasks/get", {"id": result["id"]})
            if result.get("status", {}).get("state") not in (
                None,
                "completed",
                "input-required",
            ):
                raise GatewayError("A2A task did not complete")
        text, refs = normalize(result)
        yield "delta", text
        yield "references", [json.loads(r) for r in refs]
        yield "metrics", metrics(result.get("usage"), result.get("cost"))
