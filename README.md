# AgentOrch

A local, single-user Chainlit frontend for a Microsoft Agent Framework workflow. The orchestrator discovers LiteLLM resources, caches eligible snapshots per chat, and uses a restricted harness to select one or more resources. It validates the decision and invokes the selected resources through the gateway. PostgreSQL stores completed conversation turns and source references. Langfuse receives execution metadata.

See the [documentation index](docs/README.md) for architecture, connections, authentication, history, and operations.

## Run locally

From this directory, with Python 3.12 or 3.13:

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -e .
cp .env.example .env
```

Fill in the LiteLLM endpoint and execution key, Langfuse endpoint and keys, and a PostgreSQL connection URL. Set `CHAINLIT_USERNAME`, `CHAINLIT_PASSWORD`, and `CHAINLIT_AUTH_SECRET` for the local chat login; generate a secret with `chainlit create-secret`. Use an existing local database dedicated to this application. If needed, create it on your existing server with `createdb agentorch`. The database role needs permission to create tables and indexes. The API creates its schema on startup.

With PostgreSQL running, start the application from this directory. The launcher waits for the API to finish initializing before it starts Chainlit. Press Ctrl+C to stop both services.

If your network uses a corporate certificate authority, set `CORPORATE_CA` in `.env` to the path of a PEM CA bundle. The launcher applies the bundle to the API and Chainlit processes, including OpenTelemetry trace export. Use a bundle containing every root those connections need; it replaces the default CA file for clients that honor the setting. The launcher also enables `truststore` in both processes. For direct Uvicorn or Chainlit launches, configure TLS separately.

```sh
python run.py
```

Open http://127.0.0.1:8501 and sign in with the configured Chainlit credentials. Send a message to start a conversation; use Chainlit's built-in history sidebar to reopen one. The API remains unauthenticated and intended for one local operator.

## Gateway configuration

Set LITELLM_ENDPOINT to the proxy root (a trailing /v1 is also accepted). The default routing alias is gpt5.6luna. Set ROUTING_MODEL to another discovered chat-completion model if needed. It must accept JSON-object output. Give the execution key access to the gateway OpenAPI document, model list, and relevant agent and tool operations.

Discovery checks the deployed OpenAPI paths on cache misses and expiry. The current adapters support OpenAI chat completions with SSE, LiteLLM MCP REST list/call, and A2A JSON-RPC 0.2/0.3 and 1.0 Agent Cards, legacy message streams and bounded task polling. A2A 1.0 uses non-streaming messages and bounded polling. Unsupported or unavailable discovery categories appear in the progress panel. An MCP tool must have a discovered input schema. Unannotated tools are eligible; tools marked destructive are excluded. Tools explicitly marked non-read-only require an exact server_id/tool_name entry in READ_ONLY_MCP_TOOLS. Unannotated does not mean read-only; configure gateway permissions accordingly.

The in-memory routing registry is initialized on startup and cached per chat for a configurable TTL. Each turn uses one snapshot for routing and validation; a failed refresh fails the turn rather than executing from a stale snapshot. OpenAI-compatible requests refresh on every request. GET /registry shows the latest eligible routing candidates and discovery warnings. GET /discovery remains the broader gateway inventory, including entries that are not eligible for routing. The harness receives conversation history and the eligible candidates, then the workflow validates its selection before invoking the gateway. A separate coverage assessment can expand the initial selection before consulting up to five resources concurrently and synthesizing the evidence; configure MAX_PARALLEL_RESOURCES=1 for single-resource behavior. Coverage and relevance scores are uncalibrated model estimates, not verified probabilities.

## API and observability

```sh
curl -N http://127.0.0.1:8000/chat -H 'Content-Type: application/json' \
  -d '{"message":"Find the travel policy"}'
```

The session event contains the session ID for subsequent turns and the execution and trace identifiers. Progress events report discovery and actual executor activity. Delta and references events carry answer content. A complete event follows the database commit. A terminal error or interrupted stream can leave an incomplete answer on screen. Only completed turns appear in saved history. GET /sessions lists conversations and GET /sessions/{id}/messages restores one. The backend stores user-visible messages in a serialized Microsoft Agent Framework `AgentSession`, using its `InMemoryHistoryProvider`; PostgreSQL persists the session between runs. Existing backend turns are read and carried forward on the next completed turn. Chainlit separately stores the display transcript needed for its history sidebar.

Look up the trace ID from the progress panel in Langfuse. Routing and invocation are separate observations. The app forwards available usage and cost fields. Missing measurements are unknown. Full prompt, answer, tool and reference content is sent to Langfuse by default when tracing is configured. Set LANGFUSE_CAPTURE_CONTENT=false to disable explicit content capture and Agent Framework sensitive-data capture. See [observability](docs/observability.md) for details and limits. The remote gateway may have its own logging policy.

## Verify

Install the development dependencies with `python -m pip install -e ".[dev]"` and run `python -m pytest`. To also exercise the HTTP API, real harness client and database persistence across application restarts, set TEST_DATABASE_URL to a disposable PostgreSQL database before running the tests. This test writes sessions in that database and uses a local test gateway.

For live verification, try a model question, a Sinequa search, and a request matching the discovered agent's skills. Check the selected resource, returned sources, history after reopening, and corresponding Langfuse observation. Enterprise endpoints and costs require verification with the configured services.

## Discovery and model clients

Open Swagger at http://127.0.0.1:8000/docs. GET /discovery lists gateway models, agents with Agent Card details, MCP servers and MCP tools with their input schemas. Use GET /discovery/{kind} to inspect one category. Each category reports listing failures in its warnings. Inventory visibility does not grant invocation permission.

OpenAI-compatible text chat clients can use http://127.0.0.1:8000/v1 as their base URL and enterprise-orchestrator as the model. GET /v1/models advertises the alias. POST /v1/chat/completions accepts a messages array ending in a user message and optionally stream=true. Clients own history on this endpoint. Returned references appear in the assistant text. This exposes the orchestrator as a chat model for agent clients.

Chainlit's built-in history lists conversations created after its data layer was enabled. Older conversations remain in the application database and available via the sessions API, but have not been imported into Chainlit's history.
