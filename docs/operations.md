# Operations and troubleshooting

## Configuration

Copy `.env.example` to `.env` and fill in values. Never commit credentials.

| Setting | Used for |
| --- | --- |
| `LITELLM_ENDPOINT` | Gateway root; a trailing `/v1` is accepted and removed. |
| `LITELLM_API_KEY` | Bearer credential used for gateway discovery and calls. |
| `CORPORATE_CA` | Optional path to a PEM CA bundle, loaded by `python run.py` for the API and frontend TLS clients. Relative paths are resolved from the project directory. |
| `MAX_PARALLEL_RESOURCES` | Maximum independent downstream resources per turn (1–5; default 5). Use 1 for single-resource routing. Routing and synthesis model calls are additional. |
| `RESEARCH_COVERAGE_THRESHOLD` | Coverage estimate below this value expands qualifying alternatives up to the cap; default `0.8`. |
| `RESEARCH_RELEVANCE_THRESHOLD` | Minimum estimated relevance of an added resource; default `0.5`. |
| `RESEARCH_MIN_SOURCES` | Minimum source groups targeted for research-recommended requests; default `2`, bounded by the resource cap. |
| `REGISTRY_CACHE_TTL_SECONDS` | Per-chat discovery cache lifetime in seconds (default 300); 0 disables caching. |
| `ROUTING_MODEL` | Exact discovered model ID for the harness; code default is `gpt5.6luna`. The gateway model must support JSON-object responses. |
| `DATABASE_URL` | PostgreSQL URL for the backend and Chainlit persistence. |
| `CHAINLIT_USERNAME` | Local UI account, default `local`. |
| `CHAINLIT_PASSWORD` | Nonempty local UI password. |
| `CHAINLIT_AUTH_SECRET` | Chainlit token-signing secret. Generate with `chainlit create-secret`. |
| `READ_ONLY_MCP_TOOLS` | Optional comma-separated exact `server_id/tool_name` entries overriding an explicit `readOnlyHint: false`. A destructive hint still excludes a tool. |
| `ORCH_LOG_CONTENT` | Defaults to `false`; when enabled, orchestration console logs include questions, history, decision reasons and arguments. |
| `LANGFUSE_CAPTURE_CONTENT` | Defaults to `true`; controls explicit input/output content and Agent Framework sensitive-data capture. |
| `LANGFUSE_ENDPOINT`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | Optional tracing; all three must be set to initialize Langfuse. |

The local `.env` may contain values that differ from `.env.example`; do not copy secrets into documentation or logs. The configured routing model must match the gateway inventory exactly. The public `enterprise-orchestrator` alias must not be the routing model.

## Startup and checks

With Python 3.12 or 3.13 and a dedicated PostgreSQL database, install with `python -m pip install -e '.[dev]'`, configure `.env`, and run `python run.py`. The launcher starts the API, waits for `/health`, then starts Chainlit. The API initializes the database schema; its initial registry discovery logs a warning on failure and retries on subsequent turns. Session snapshots are cached with a TTL; stateless OpenAI-compatible calls refresh each turn. It does not automatically start PostgreSQL, LiteLLM, Ollama or Langfuse.

- UI: `http://127.0.0.1:8501`
- API documentation: `http://127.0.0.1:8000/docs`
- `curl http://127.0.0.1:8000/health`
- `curl http://127.0.0.1:8000/registry`
- `curl http://127.0.0.1:8000/discovery`
- `python -m pytest -q`: unit and mock-based integration coverage. `TEST_DATABASE_URL` enables the separate test that writes to a disposable PostgreSQL database and exercises a local test gateway; omit it to skip that test.

Check the returned warnings, selected resource, answer and references in a real environment. Look up the trace ID in Langfuse when tracing is configured. Mock tests do not verify live gateway API compatibility, database permissions, actual billing or remote trace correlation.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Login fails | Set a nonempty `CHAINLIT_PASSWORD`, the correct username, and `CHAINLIT_AUTH_SECRET`; restart Chainlit. |
| Sidebar missing or empty | Confirm login and PostgreSQL connectivity, that the API created Chainlit tables, and that the conversation was created after the Chainlit data layer was enabled. Earlier backend sessions are not automatically imported into the sidebar. |
| Chainlit reports `column "autoCollapse" ... does not exist` | Restart the updated API with a database role permitted to alter the `steps` table. Startup adds the missing column without dropping existing chat data. |
| Chainlit warns that its storage client is not initialized | This refers to storage for uploaded files and other elements, not PostgreSQL chat messages. File uploads are disabled in this application, and no element storage provider is configured. |
| `Routing model unavailable` | Compare `ROUTING_MODEL` exactly to `/discovery/models`; check the gateway key and supported chat endpoint. |
| Tool visible in `/discovery` but absent from `/registry` | Check its schema, server ID, read-only annotation, destructive hint and allowlist; also check discovery warnings. |
| Discovery fails on a different machine | Compare its `LITELLM_ENDPOINT` (including any gateway path prefix), configured routing model, network/VPN/proxy and trusted CA settings. Inspect `/discovery` and `/registry` warnings for missing OpenAPI operations, HTTP status codes, and policy exclusions. Share sanitized output only; never share API keys. |
| Agent visible but unavailable | Check the Agent Card version, card retrieval and advertised gateway operations. JSON-RPC versions 0.2, 0.3 and 1.0 are supported; other bindings and versions are excluded. |
| A2A task completes but the agent reports an analysis failure | Check the agent error code, diagnostic fingerprint and Langfuse trace. A completed transport task does not prove that the agent's internal analysis succeeded. Share the sanitized diagnostic with the agent owner; investigate its input contract and planner. |
| Registry appears stale | `/registry` reports the last published snapshot and does not trigger refresh. Native chat refreshes on a cache miss or expiry; stateless calls refresh each time. Failure warnings are shown in progress. |
| Only one resource selected | Check `routing.coverage_assessment` in Langfuse and `routing.coverage_assessed` console logs for the estimated coverage, candidate scores, thresholds and rejection reasons. Assessment failure or too few qualifying sources is reported in progress. Model scores are not calibrated probabilities. |
| Clarification instead of a tool call | Inspect eligible descriptions and schemas, user context, and workflow progress. The harness makes a probabilistic selection; it is not guaranteed to choose a particular tool. |
| No Langfuse trace | Check all three settings and the configured endpoint. Tracing failures do not intentionally stop chat. |
| TLS certificate verification fails | Configure `CORPORATE_CA` with a readable PEM trust bundle containing the relevant corporate CA and any other roots needed by gateway and Langfuse connections. Restart with `python run.py` and inspect TLS errors; the configured bundle replaces the default CA file for clients that honor it. Certificate verification remains enabled. |
| Stream ends without completion | Check API and gateway logs, timeouts and downstream errors. Partial text may have appeared even though the turn was not committed. |
