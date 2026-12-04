# Connections and protocols

## Connections

| From → to | Connection | Credentials and purpose |
| --- | --- | --- |
| Browser → Chainlit | HTTP/WebSocket, normally `127.0.0.1:8501` | Chainlit local password login and signed session token. |
| Chainlit → FastAPI | HTTP and server-sent events (SSE), `127.0.0.1:8000` | No backend authentication. `/chat` supplies session and workflow events. |
| Chainlit → PostgreSQL | SQLAlchemy async engine with asyncpg | `DATABASE_URL`; stores Chainlit users, threads, steps and related records. |
| FastAPI → PostgreSQL | asyncpg | `DATABASE_URL`; stores application sessions and creates the schema at startup. |
| FastAPI → LiteLLM | HTTP with bearer key | `LITELLM_ENDPOINT` and `LITELLM_API_KEY`; discovery, routing and downstream invocation. |
| FastAPI → Langfuse | Langfuse SDK | Optional endpoint and public/secret keys; OpenTelemetry observations. |

The launcher binds both services to loopback. It does not configure TLS, a reverse proxy, or authentication for FastAPI. An independently deployed process may have different network exposure.

## Gateway discovery and execution

The connector first reads the gateway's `openapi.json` and only uses recognized operations present in its paths. Availability depends on both the gateway API and execution key.

| Resource | Discovery | Invocation |
| --- | --- | --- |
| Model | `GET /v1/models` or `/models` plus a supported chat-completions operation. | OpenAI-compatible chat completions with SSE, including an expected `[DONE]` marker. History and current prompt are sent to the selected model. |
| MCP | `GET /mcp-rest/tools/list`; each eligible tool needs a server ID, name and input schema. | `POST /mcp-rest/tools/call` with `server_id`, `name` and validated `arguments`. Schema-valid unannotated tools can be routed; destructive tools are excluded. |
| A2A | `GET /v1/agents` and a supported Agent Card endpoint. Supported JSON-RPC protocol versions are 0.2, 0.3 and 1.0. | Versions 0.2/0.3 use `message/send` and optional `message/stream`; 1.0 uses `SendMessage` and `A2A-Version: 1.0`. Working tasks are polled up to 20 times with `tasks/get` or `GetTask`, respectively. |

The broader discovery API also lists MCP servers and tools, including entries that cannot be routed. Agent Card data and tool descriptions are used as routing metadata. The adapter selects a supported JSON-RPC interface and invokes only the gateway endpoint, never an arbitrary URL from the Agent Card. A2A 1.0 streaming is not implemented; the adapter uses message send and polling. Other bindings or versions are excluded with warnings.

An MCP tool without a read-only annotation is eligible, as requested for this deployment. A destructive hint excludes the tool even if allowlisted. A tool explicitly marked `readOnlyHint: false` requires its exact `server_id/tool_name` in `READ_ONLY_MCP_TOOLS`. An allowlist entry does not make an undiscovered tool available. Unannotated tools may still have side effects: limit gateway access to the capabilities this deployment is allowed to invoke.

For model invocation, the connector forwards the existing text history. For A2A it sends the routing decision's standalone query, or the original query if none was supplied. MCP receives the selected tool arguments. After a successful MCP call, the configured routing model receives the question, conversation and complete tool result through the same gateway and writes an attributed answer. References are forwarded separately. If synthesis fails, the original tool result is presented with a clear label. This extra model call has its own latency and cost; it may produce an imperfect interpretation, so the original tool data and trace remain important for verification.

A completed A2A transport task can still contain an application-level failure. When a returned message or artifact explicitly reports `analysis_status: failed`, the connector returns a clear failure message with any error code and diagnostic fingerprint. It records an `invocation.application_failed` diagnostic and marks the invocation and request observations as errors. A completed SSE response in this case means that the failure message was delivered and saved; it does not mean the downstream analysis succeeded. This handling does not diagnose or repair the downstream agent's planner.

## Application endpoints

| Endpoint | Purpose |
| --- | --- |
| `GET /health` | Process health response. |
| `POST /chat` | Native session-based chat; emits `session`, `progress`, `delta`, `references`, `complete` and `error` SSE events as applicable. |
| `GET /sessions` and `GET /sessions/{id}/messages` | List application sessions and restore their backend conversation messages. |
| `GET /registry` | View the most recently published eligible in-memory snapshot. |
| `GET /discovery` and `GET /discovery/{kind}` | Query broader gateway inventory; categories are `models`, `agents`, `mcp-servers` and `mcp-tools`. |
| `GET /v1/models` | Advertise `enterprise-orchestrator`. |
| `POST /v1/chat/completions` | OpenAI-compatible text messages; optional SSE streaming, client-owned history. |

`/v1/chat/completions` accepts a nonempty message list ending in a nonempty user message. Streaming emits assistant-compatible chunks; references are appended to assistant text. It does not persist server-side conversation history. The APIs are unauthenticated in this local deployment.

## Timeouts, telemetry and errors

The FastAPI chat paths apply a 120-second overall timeout; each parallel research invocation has a 60-second timeout; gateway HTTP clients are configured with a 45-second timeout, and Chainlit waits up to 130 seconds. A2A polling is also bounded. These limits do not guarantee a remote task has stopped if the local request ends.

When all Langfuse settings are configured, the application exports active OpenTelemetry observations for discovery, routing, validation and invocation. Full input and output capture is enabled by default, including user conversation and tool data; set `LANGFUSE_CAPTURE_CONTENT=false` to disable the application's explicit content capture and Agent Framework sensitive-data capture. Trace context is injected into gateway requests, but downstream trace correlation has not been verified. See [observability](observability.md) for content controls and verification.

Multi-resource research passes each successful result and its references to a gateway model for comparison. The response lists successful source IDs and notes failed sources and truncation. This is one parallel wave, not an autonomous or dependent multi-step research loop. The application does not retry uncertain operations.
