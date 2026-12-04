# Architecture and request flow

AgentOrch is a local, single-operator application. Chainlit provides the UI; FastAPI hosts the chat APIs; Microsoft Agent Framework (MAF) executes a workflow; LiteLLM is the gateway for routing model calls and downstream resources. PostgreSQL stores conversation state and Chainlit's UI records. Langfuse is optional and receives execution observations.

```mermaid
flowchart LR
    Browser -->|login and chat| Chainlit
    Chainlit -->|HTTP and SSE /chat| API[FastAPI]
    Clients[OpenAI-compatible clients] -->|/v1/chat/completions| API
    Chainlit -->|thread and message records| DB[(PostgreSQL)]
    API -->|conversation state| DB
    API --> WF[MAF workflow]
    WF --> Registry[In-memory eligible registry]
    Registry -->|discovery| Gateway[LiteLLM gateway]
    WF -->|routing model| Gateway
    WF -->|selected model, MCP tool, or A2A agent| Gateway
    WF -.->|OTel observations| Langfuse
```

The arrows represent separate connections. Chainlit's UI authentication does not protect the FastAPI API; see [authentication](frontend-auth-history.md). The diagram does not imply that LiteLLM is already configured to expose this application as a virtual model.

## What happens on a native chat turn

1. Chainlit sends the message and, for an existing chat, the backend session ID to `POST /chat`.
2. The API creates a session or checks that the ID exists, then starts an SSE stream. Under a PostgreSQL transaction and row lock, it loads prior user-visible messages and references.
3. The MAF workflow's `discover` executor refreshes the in-memory registry from the gateway. It emits the number of eligible resources and discovery warnings. The configured routing model must appear in the discovered model inventory.
4. The `route` executor sends the current question, prior history and eligible resource descriptions to the restricted harness. The harness returns a JSON `Decision`: invoke one exact resource ID with arguments, or clarify with a reason.
5. The `validate` executor checks the selected ID and resource kind. For MCP, it validates arguments against the discovered JSON Schema; other resource kinds must not have invocation arguments. It also rejects the public orchestrator alias.
6. Conditional edges select one `model`, `mcp`, `a2a` or `clarify` executor. The invocation uses the gateway connector. After an MCP call, the configured routing model produces an attributed answer from the tool response; if that fails, the original result is labeled and returned. References are preserved.
7. On a successful, nonempty answer, the API saves the completed user and assistant messages and references to the Agent Framework session and commits. It emits `complete` after the commit. On failure it emits an `error`; an incomplete stream can already have displayed text.

The `POST /v1/chat/completions` endpoint uses the same workflow, but its caller supplies the authoritative message history. It does not use the application's server-side conversation session.

## How dynamic routing works

The workflow graph is rebuilt for a turn from a fixed set of MAF executors and conditional edges. The graph does **not** generate new executor types for each discovered resource. A newly discovered eligible tool or agent becomes a routing candidate for an existing executor. The harness selects a resource; it does not directly execute gateway tools. There is one selected downstream resource per turn and no autonomous multi-tool loop. For MCP responses, the invocation executor additionally calls the routing model to synthesize an answer.

The harness gets conversation history as JSON input to the routing request. Its internal routing output is separate from the user-visible conversation. Harness file memory, web search, todo/mode tools, compaction and automatic tool approval are disabled in the current configuration.

## Registry and inventory

`ResourceRegistry` is an in-memory snapshot of **eligible** resources, not a complete local copy of all gateway entries. It is initialized at startup and refreshed on each turn. A turn uses the snapshot returned by its refresh for both routing and validation. If discovery itself fails, that turn fails rather than falling back to an older snapshot. Individual category failures may yield a partial snapshot with warnings. A successful earlier snapshot remains inspectable via `GET /registry` until replaced; the endpoint does not refresh it.

`GET /discovery` queries the gateway separately and shows a broader inventory, including resources that are not eligible for routing. Visibility there is not authorization to invoke. MCP tools require a schema. Unannotated tools are eligible; destructive hints exclude them and explicit non-read-only hints require an allowlist entry. An absent hint does not guarantee read-only behavior. A2A eligibility requires a supported Agent Card protocol version and discovered operations. The public model alias is excluded to reduce self-invocation.

## Current scope

- Native MAF workflow events supply progress and outputs; there is no separate workflow runtime or event broker.
- There is no workflow checkpointing, durable resume, multi-step planning, authenticated registry refresh endpoint, model-metadata override, or local infrastructure bootstrap.
- There is no per-user authorization on the backend or direct ownership check for session IDs. The deployment assumes one trusted local operator.
- A live gateway, PostgreSQL and Langfuse deployment are external dependencies; the repository's mock-based tests do not establish compatibility with a particular enterprise deployment.

For design intent beyond what is currently implemented, see [plan1](plan/plan1).
