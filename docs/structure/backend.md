# Backend structure

This is the target layout for the backend refactor. The first structural pass
moves the gateway adapter into `app/connectors/` and records the remaining target
layout. It keeps HTTP behavior and gateway protocols intact. Runtime fixes for
gateway tool invocation are a separate follow-up.

```text
app/
├── api/
│   ├── routes/
│   │   ├── chat.py          # Native /chat and session endpoints
│   │   ├── completions.py   # OpenAI-compatible /v1 endpoints
│   │   └── discovery.py     # Read-only gateway inventory endpoints
│   ├── schemas/             # HTTP request and response models
│   └── dependencies.py      # App-state dependency accessors
├── core/
│   ├── config.py            # Environment-backed settings
│   ├── lifespan.py          # Database and client startup/shutdown
│   └── errors.py            # Application error types and HTTP mapping
├── orchestration/
│   ├── agent.py             # MAF harness construction and routing prompt
│   ├── decisions.py         # Typed routing decision model
│   ├── workflow.py          # MAF WorkflowBuilder graph construction
│   └── executors/
│       ├── discovery.py
│       ├── routing.py
│       ├── validation.py
│       ├── invocation.py    # Dispatch to the selected connector
│       └── response.py      # Normalize outputs and workflow events
├── connectors/
│   ├── base.py              # Shared connector/resource contracts
│   ├── litellm/
│   │   ├── client.py        # Gateway HTTP/OpenAI clients and auth
│   │   ├── discovery.py     # OpenAPI-backed capability discovery
│   │   └── resources.py     # Model, MCP and A2A adapters
│   ├── mcp.py               # MCP list/call protocol adapter
│   └── a2a.py               # A2A card, message and task adapter
├── storage/
│   ├── sessions.py          # Conversation/session persistence
│   └── turns.py             # Completed turn persistence
├── observability/
│   └── langfuse.py          # Trace and usage helpers
└── main.py                  # FastAPI app assembly only
```

## Ownership rules

- `api` validates HTTP input, calls application services, and translates results
  to HTTP/SSE. It does not discover or invoke gateway protocols directly.
- `orchestration` owns the Microsoft Agent Framework agent and workflow graph.
  Executors use typed messages and conditional edges; they do not implement a
  second workflow runtime.
- `connectors` owns communication with LiteLLM and the protocols exposed through
  it. Connector methods return normalized application results and raise typed
  connector errors.
- `storage` owns database queries. Workflow and API code use storage functions
  rather than embedding SQL in route handlers.
- `observability` records workflow and gateway measurements without owning
  business decisions.
- `core` owns process configuration, lifecycle, and shared error mapping.

## MAF invocation boundary

The harness is the routing/reasoning component. It receives the conversation and
eligible resource descriptions and returns a typed decision. It is not given
gateway tools to call automatically. A deterministic MAF validation executor
checks the selected resource and MCP input schema, then a conditional edge routes
to the MCP, A2A, or model connector. The connector invokes the selected resource
through LiteLLM. This keeps resource selection dynamic while keeping execution
inside the inspectable MAF workflow and behind gateway policy.

Keep the graph single-resource for this version. Do not add a generic tool loop,
unbounded agent loop, or direct service credentials to the harness.

## Migration map from the current files

| Current module | Target modules |
| --- | --- |
| `app/main.py` | `app/main.py`, `app/core/lifespan.py`, `app/api/routes/chat.py`, `app/storage/` |
| `app/interfaces.py` | `app/api/routes/completions.py`, `app/api/routes/discovery.py`, `app/api/schemas/` |
| `app/workflow.py` | `app/orchestration/agent.py`, `decisions.py`, `workflow.py`, `executors/` |
| `app/gateway.py` | `app/connectors/litellm/`, `app/connectors/mcp.py`, `app/connectors/a2a.py` |
| `app/telemetry.py` | `app/observability/langfuse.py` |

The current codebase has completed the first migration step: `app/gateway.py` is
now `app/connectors/gateway.py`. The finer LiteLLM, MCP and A2A module split is
deferred until invocation behavior has been diagnosed, so protocol code is not
reorganized while it is still under investigation.

Move modules in small steps and update package discovery/imports at each step.
Keep `app.main:app` as the ASGI entry point so the launcher and deployment
configuration remain stable.

## Deferred to the next pass

- Diagnose the exact LiteLLM MCP/A2A endpoint and payload failures.
- Correct tool invocation and streaming behavior based on gateway responses.
- Rework the workflow event/error mapping and add tests after the behavior is
  understood.
- Decide whether MAF session state or workflow checkpoints are needed; the
  current persisted conversation history remains the source of chat context.

## Microsoft Agent Framework references

The structure follows the official [workflow overview](https://learn.microsoft.com/en-us/agent-framework/concepts/workflows/?pivots=programming-language-python), [WorkflowBuilder and execution guide](https://learn.microsoft.com/en-us/agent-framework/concepts/workflows/builder-and-execution?pivots=programming-language-python), and [executor guide](https://learn.microsoft.com/en-us/agent-framework/concepts/workflows/executors). These describe typed executors, messages, conditional edges, workflow outputs, and event streaming.

The official [Python harness guide](https://learn.microsoft.com/en-us/agent-framework/get-started/harness) describes `create_harness_agent` as a bundle of capabilities such as tool invocation, context management, and session support. For this router, keep the harness without gateway tools: automatic harness tool calls would skip the workflow's resource validation boundary. See also Microsoft's [harness samples](https://github.com/microsoft/agent-framework/tree/main/python/samples/02-agents/harness).

The installed workspace reports `agent-framework-core==1.26.0`; retain the repository's explicit pin during the folder move and use signatures from that installed version. The current online docs can evolve independently of the pinned package. Confirm API compatibility before adopting newer options or changing dependencies.
