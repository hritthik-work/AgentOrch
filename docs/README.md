# AgentOrch documentation

These documents describe the current code, not a promised production architecture.

- [Coding-agent guide](agent-guide.md) and [development logs](devlogs/): instructions and change records.
- [Architecture and request flow](architecture.md): the components, registry, MAF workflow, and execution boundary.
- [Connections and protocols](connections.md): gateway discovery, MCP, A2A, model streaming, Langfuse, and API contracts.
- [Frontend, authentication, and history](frontend-auth-history.md): Chainlit sign-in, sidebar, backend session storage, and limitations.
- [Observability and Langfuse](observability.md): trace structure, content capture, propagation and verification.
- [Operations and troubleshooting](operations.md): configuration, startup, verification, and common failure modes.
- [Backend code map](structure/backend.md): where to find the implementation and which parts of the proposed layout remain unfinished.
- [Original architecture plan](plan/plan1): design intent and future ideas; it is not an implementation checklist showing completed work.

For installation, see the [root README](../README.md). The API's generated reference is available at `http://127.0.0.1:8000/docs` while the application is running.
