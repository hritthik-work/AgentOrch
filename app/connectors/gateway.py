"""Gateway discovery and single-resource execution. All paths are gateway relative."""

import asyncio
import json
import re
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
    protocol_version: str = ""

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
            "protocol_version": self.protocol_version or None,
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


def a2a_application_failure(value):
    """Recognize explicit business failures in A2A message or artifact payloads."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    if isinstance(value, list):
        return next(
            (failure for item in value if (failure := a2a_application_failure(item))),
            None,
        )
    if not isinstance(value, dict):
        return None
    analysis_status = value.get("analysis_status")
    if isinstance(analysis_status, str) and analysis_status.lower() == "failed":
        diagnostic = value.get("diagnostic")
        diagnostic = diagnostic if isinstance(diagnostic, dict) else {}
        return {
            "summary": value.get("summary")
            if isinstance(value.get("summary"), str)
            else None,
            "error_code": value.get("error_code")
            if isinstance(value.get("error_code"), str)
            else None,
            "fingerprint": diagnostic.get("failure_fingerprint")
            if isinstance(diagnostic.get("failure_fingerprint"), str)
            else None,
        }
    for key in (
        "artifacts",
        "artifact",
        "parts",
        "message",
        "text",
        "data",
        "structuredContent",
    ):
        if key in value and (failure := a2a_application_failure(value[key])):
            return failure
    return None


def a2a_failure_text(failure):
    lines = [
        "The selected A2A agent reported that it could not complete the requested analysis."
    ]
    if failure["summary"]:
        lines.append(failure["summary"])
    if failure["error_code"]:
        lines.append(f"Agent error code: {failure['error_code']}.")
    if failure["fingerprint"]:
        lines.append(f"Diagnostic fingerprint: {failure['fingerprint']}.")
    lines.append("Please share the diagnostic information with the agent owner.")
    return "\n\n".join(lines)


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
                if hints.get("readOnlyHint") is not None and not isinstance(
                    hints["readOnlyHint"], bool
                ):
                    warnings.append(
                        f"MCP tool {server}/{name} excluded: invalid read-only annotation"
                    )
                    continue
                if hints.get("destructiveHint") or (
                    hints.get("readOnlyHint") is False
                    and f"{server}/{name}" not in self.approved
                ):
                    reason = (
                        "destructive_hint"
                        if hints.get("destructiveHint")
                        else "not_read_only"
                    )
                    diagnostics.event(
                        "discovery.tool_excluded",
                        resource=f"mcp:{server}/{name}",
                        reason=reason,
                    )
                    warnings.append(f"MCP tool {server}/{name} excluded: {reason}")
                    excluded["policy"] += 1
                    continue
                if isinstance(t.get("inputSchema"), dict):
                    diagnostics.event(
                        "discovery.tool_eligible",
                        resource=f"mcp:{server}/{name}",
                        policy="read_only_hint"
                        if hints.get("readOnlyHint") is True
                        else "explicit_allowlist"
                        if f"{server}/{name}" in self.approved
                        else "unannotated",
                    )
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
                    interfaces = card.get("supportedInterfaces")
                    if interfaces:
                        versions = [
                            str(i.get("protocolVersion", ""))
                            for i in interfaces
                            if isinstance(i, dict)
                            and str(i.get("protocolBinding", "")).upper()
                            in ("JSONRPC", "JSON-RPC")
                        ]
                        version = next(
                            (
                                v
                                for v in versions
                                if re.fullmatch(r"(?:0\.[23]|1\.0)(?:\.\d+)?", v)
                            ),
                            "",
                        )
                    else:
                        version = str(card.get("protocolVersion", "0.3"))
                    if not re.fullmatch(r"(?:0\.[23]|1\.0)(?:\.\d+)?", version):
                        diagnostics.event(
                            "discovery.agent_excluded",
                            resource=f"a2a:{name}",
                            reason="unsupported_protocol_version",
                            protocol_version=version
                            or "unsupported JSON-RPC interface",
                        )
                        raise GatewayError("Unsupported A2A version")
                    stream_path = ""
                    if (
                        not version.startswith("1.")
                        and (card.get("capabilities") or {}).get("streaming")
                        and "post" in paths.get("/a2a/{agent_id}/message/stream", {})
                    ):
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
                            protocol_version=version,
                        )
                    )
                except (httpx.HTTPError, ValueError, TypeError, AttributeError) as exc:
                    reason = (
                        "unsupported JSON-RPC protocol version or binding"
                        if isinstance(exc, GatewayError)
                        and str(exc) == "Unsupported A2A version"
                        else f"Agent Card unavailable or invalid ({type(exc).__name__})"
                    )
                    warnings.append(f"A2A agent {name} excluded: {reason}")
                    diagnostics.event(
                        "discovery.agent_unavailable",
                        resource=f"a2a:{name}",
                        reason=reason,
                    )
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
            is_v1 = resource.protocol_version.startswith("1.")

            async def rpc(method, params):
                diagnostics.event(
                    "a2a.request",
                    resource=resource.id,
                    protocol_version=resource.protocol_version or "0.3",
                    method=method,
                )
                data = await self.request(
                    "POST",
                    resource.path,
                    **({"headers": {"A2A-Version": "1.0"}} if is_v1 else {}),
                    json={
                        "jsonrpc": "2.0",
                        "id": str(uuid4()),
                        "method": method,
                        "params": params,
                    },
                )
                if "error" in data:
                    error = data["error"]
                    code = error.get("code") if isinstance(error, dict) else None
                    diagnostics.event(
                        "a2a.rpc_error", resource=resource.id, method=method, code=code
                    )
                    raise GatewayError(
                        f"A2A {method} request failed (JSON-RPC code {code})"
                    )
                if not isinstance(data.get("result"), dict):
                    raise GatewayError(f"A2A {method} returned an invalid response")
                return data["result"]

            params = {
                "message": {
                    "role": "ROLE_USER" if is_v1 else "user",
                    "messageId": str(uuid4()),
                    "parts": [{"text": query}]
                    if is_v1
                    else [{"kind": "text", "text": query}],
                }
            }
            if not is_v1:
                params["message"]["kind"] = "message"
            if resource.stream_path:
                body = {
                    "jsonrpc": "2.0",
                    "id": str(uuid4()),
                    "method": "message/stream",
                    "params": params,
                }
                terminal = False
                reported_failure = False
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
                        if (
                            payload
                            and not reported_failure
                            and (failure := a2a_application_failure(payload))
                        ):
                            reported_failure = True
                            yield "raw_result", payload
                            yield (
                                "resource_error",
                                {
                                    "error_code": failure["error_code"],
                                    "fingerprint": failure["fingerprint"],
                                },
                            )
                            yield "delta", a2a_failure_text(failure)
                        elif payload and not reported_failure:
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
            result = await rpc("SendMessage" if is_v1 else "message/send", params)
            is_task = False
            if is_v1:
                if ("task" in result) == ("message" in result):
                    raise GatewayError("A2A SendMessage returned an invalid result")
                is_task = "task" in result
                result = result.get("task") or result.get("message")
                if not isinstance(result, dict):
                    raise GatewayError("A2A SendMessage returned an invalid result")

            def state_of(value):
                state = value.get("status", {}).get("state")
                return (
                    state.removeprefix("TASK_STATE_").lower().replace("_", "-")
                    if isinstance(state, str)
                    else None
                )

            for _ in range(20):
                state = state_of(result)
                diagnostics.event("a2a.task_status", resource=resource.id, state=state)
                if state not in ("submitted", "working"):
                    break
                if not result.get("id"):
                    raise GatewayError("A2A working task has no ID")
                await asyncio.sleep(1)
                result = await rpc(
                    "GetTask" if is_v1 else "tasks/get", {"id": result["id"]}
                )
            if (is_task and state_of(result) is None) or state_of(result) not in (
                None,
                "completed",
                "input-required",
            ):
                raise GatewayError("A2A task did not complete")
        if resource.kind == "a2a" and (failure := a2a_application_failure(result)):
            yield "raw_result", result
            yield (
                "resource_error",
                {
                    "error_code": failure["error_code"],
                    "fingerprint": failure["fingerprint"],
                },
            )
            yield "delta", a2a_failure_text(failure)
            yield "metrics", metrics(result.get("usage"), result.get("cost"))
            return
        text, refs = normalize(result)
        yield "delta", text
        yield "references", [json.loads(r) for r in refs]
        yield "metrics", metrics(result.get("usage"), result.get("cost"))
