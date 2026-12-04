# Backend code map

This page describes the current layout. The original desired structure is discussed in [plan1](../plan/plan1); it should not be read as a list of completed modules.

```text
app/
  main.py                    FastAPI app, lifecycle, native chat and sessions
  interfaces.py              discovery, registry and OpenAI-compatible endpoints
  workflow.py                compatibility re-exports
  connectors/
    gateway.py               LiteLLM discovery and model/MCP/A2A invocation
    langfuse.py              Langfuse client and observation helpers
  agents/
    harness.py               restricted routing harness
  prompts/
    routing.py               routing instructions
    synthesis.py             response instructions
  orchestration/
    harness.py               compatibility import
    registry.py              eligible resource snapshots
    schemas.py               decision and workflow messages
    workflow.py              MAF graph and event consumption
    executors/
      entry.py               discovery / snapshot capture
      routing.py             harness decision
      validation.py          selection and argument validation
      invocation.py          model, MCP, A2A and clarification branches
      research.py            bounded parallel research and synthesis
  storage/
    history.py               MAF conversation session persistence
frontend/chainlit_app.py     Chainlit UI, login and resume
db/schema.sql               application and Chainlit tables
```

`app.main:app` remains the ASGI entry point. `main.py` still owns configuration, startup and some session SQL; `interfaces.py` still combines several API concerns. There are no separate `api/`, `core/`, individual protocol connector packages or response executor at present. The MAF graph contains real executors; dynamic resource selection uses fixed executor types, including a bounded research executor. See [architecture](../architecture.md) for the request path and [connections](../connections.md) for protocol details.

The project pins `agent-framework-core==1.26.0` and `agent-framework-openai==1.18.2`. Verify API compatibility and dependency security before changing those versions; online framework documentation can describe a newer release.
