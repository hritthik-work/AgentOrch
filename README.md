# Enterprise Agent Orchestrator (V1 scaffold)

A small FastAPI host with a native Microsoft Agent Framework workflow. The workflow currently proves the MAF executor graph and exposes native and OpenAI-compatible chat routes. Gateway discovery and downstream resource invocation remain to be connected after a LiteLLM endpoint and its OpenAPI document are available.

## Security

`agent-framework` is pinned to `1.26.0`. Microsoft reports that `1.26.1` and `1.26.2` were uploaded without authorization and contained credential-stealing code; do not install them or run an environment that received them. Review Microsoft’s [security update](https://devblogs.microsoft.com/agent-framework/microsoft-agent-framework-repository-update/) and rotate credentials/rebuild if an affected version was installed. This scaffold has not installed or executed dependencies.

## Run

Requires Python 3.11–3.13 and `uv`.

```sh
uv sync
uv run uvicorn app.main:app --reload
```

Try `GET /health`, `GET /v1/models`, or `POST /chat` with `{"message":"hello"}`. Start local PostgreSQL from Docker Desktop with `docker compose --env-file .env -f infra/compose.yaml up -d postgres`. It listens only on `127.0.0.1:5433`; the database/user are `orchestrator`. Check it with `docker compose --env-file .env -f infra/compose.yaml ps` and stop it with `docker compose --env-file .env -f infra/compose.yaml down` (the database volume is retained). The `.env` file supplies the local password and `DATABASE_URL`. The local LiteLLM configuration is only a virtual-model registration template; configure an approved reasoning model and key before sending requests. Do not use production credentials in an unreviewed local environment.

Chainlit entrypoint: `chainlit run ui/chainlit_app.py`.

## Implemented and pending

- Implemented: pinned dependency declaration, typed request/route schemas, native MAF executor graph, FastAPI health/model/chat routes, Chainlit HTTP client, and a minimal local infrastructure template.
- Not yet implemented: live LiteLLM OpenAPI discovery, resource registry refresh, harness backed by the gateway, structured routing and MCP/A2A/chat execution, PostgreSQL session/message/execution persistence, workflow checkpoint storage, Langfuse/OpenTelemetry wiring, authentication, streaming, usage/cost propagation, local synthetic protocol fixtures, and enterprise virtual-model registration.
- Not verified: package installation, MAF compatibility at runtime, gateway connectivity, or any enterprise integration. No gateway credentials or URL were present in the workspace. The specified discovery inventory is treated as an expectation, not as observed data.

The next step is to supply the approved LiteLLM base URL and a restricted execution key, then inspect its published OpenAPI schema and wire only the endpoints it actually exposes.
