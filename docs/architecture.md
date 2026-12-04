# Architecture and request flow

For a stakeholder-oriented view and walkthrough, see the [V5 stakeholder architecture](v5-stakeholder-architecture.md).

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
3. The MAF workflow's `discover` executor loads an in-memory registry snapshot for the chat session. It refreshes on a cache miss or expiry and emits the number of eligible resources and discovery warnings. The configured routing model must appear in the discovered model inventory.
4. The `route` executor sends the current question, prior history and eligible resource descriptions to the restricted harness. The harness returns a JSON `Decision`: invoke one resource, invoke a bounded list of independent resources, or clarify with a reason.
5. When more than one resource is permitted, a separately instructed coverage harness assesses the initial selection before retrieval and may add relevant resources using configured coverage and relevance thresholds. Its scores are uncalibrated model estimates. The `validate` executor checks all selected IDs and resource kinds before starting any invocation. For MCP, it validates arguments against the discovered JSON Schema; other resource kinds must not have invocation arguments. It also rejects the public orchestrator alias.
6. Conditional edges select a single `model`, `mcp`, `a2a`, `clarify`, or multi-resource `research` executor. Research calls independent resources concurrently, collects results and failures, then asks the configured model to compare the evidence and synthesize an attributed answer. The single MCP path also synthesizes an answer, falling back to a labeled original result if synthesis fails. References are preserved.
7. On a successful, nonempty answer, the API saves the completed user and assistant messages and references to the Agent Framework session and commits. It emits `complete` after the commit. On failure it emits an `error`; an incomplete stream can already have displayed text.

The `POST /v1/chat/completions` endpoint uses the same workflow, but its caller supplies the authoritative message history. It does not use the application's server-side conversation session.

## How dynamic routing works

The workflow graph is rebuilt for a turn from a fixed set of MAF executors and conditional edges. The graph does **not** generate new executor types for each discovered resource. A newly discovered eligible tool or agent becomes a routing candidate for an existing executor. The harness selects a resource; it does not directly execute gateway tools. The harness may select up to `MAX_PARALLEL_RESOURCES` independent resources, with a hard maximum of five; setting it to 1 restores single-resource routing. There is no autonomous multi-tool loop or dependent multi-step planning. Routing and response synthesis are additional model calls outside the resource limit.

The coverage assessment targets a configurable minimum number of distinct source groups for research-recommended questions. It preserves the initial selection, validates additional candidates and reports when the assessment fails or the minimum cannot be met. MCP tools on the same server count as one source group; different IDs do not prove source independence. The harness gets conversation history as JSON input to the routing request. Its internal routing output is separate from the user-visible conversation. Harness file memory, web search, todo/mode tools, compaction and automatic tool approval are disabled in the current configuration.

## Registry and inventory

`ResourceRegistry` is an in-memory snapshot of **eligible** resources, not a complete local copy of all gateway entries. It is initialized at startup and cached per native chat session for `REGISTRY_CACHE_TTL_SECONDS` (default 300 seconds), with at most 256 session entries per process. A cache miss or expiry triggers discovery; expired snapshots are not used when refresh fails. Discovery category failures are not cached. A turn uses one snapshot for routing and validation. OpenAI-compatible requests do not have a server session and discover on each call. `GET /registry` exposes the most recently refreshed snapshot, not necessarily a particular session’s snapshot.

`GET /discovery` queries the gateway separately and shows a broader inventory, including resources that are not eligible for routing. Visibility there is not authorization to invoke. MCP tools require a schema. Unannotated tools are eligible; destructive hints exclude them and explicit non-read-only hints require an allowlist entry. An absent hint does not guarantee read-only behavior. A2A eligibility requires a supported Agent Card protocol version and discovered operations. The public model alias is excluded to reduce self-invocation.

## Current scope

- Native MAF workflow events supply progress and outputs; there is no separate workflow runtime or event broker.
- There is no workflow checkpointing, durable resume, dependent multi-step planning, authenticated registry refresh endpoint, model-metadata override, cross-worker cache, or local infrastructure bootstrap.
- There is no per-user authorization on the backend or direct ownership check for session IDs. The deployment assumes one trusted local operator.
- A live gateway, PostgreSQL and Langfuse deployment are external dependencies; the repository's mock-based tests do not establish compatibility with a particular enterprise deployment.

For design intent beyond what is currently implemented, see [plan1](plan/plan1).
