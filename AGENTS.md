# AgentOrch instructions for coding agents

These instructions apply to this repository. Follow the user's current request and any higher-priority instructions when they conflict with this file.

## Project boundaries

- Read `docs/README.md` and the relevant architecture, protocol, and operations documents before changing behavior. Treat `docs/plan/plan1` as a historical plan, not proof that a feature exists.
- Keep LiteLLM as the gateway for routing-model, MCP, A2A, and downstream model calls. Do not send gateway credentials to Agent Card URLs or invoke those URLs directly.
- Use the existing Microsoft Agent Framework workflow and executors; validate selected resource IDs and MCP argument schemas before execution. Do not add retries or replay for downstream operations unless their safety is established.
- Honor the user's current tool policy: unannotated MCP tools are eligible, explicit destructive hints exclude them, and explicitly non-read-only tools require the configured allowlist. Do not assume an unannotated tool is actually read-only.
- Keep user-visible conversation history, Chainlit display history, and internal routing context distinct. Preserve existing conversations and make database schema changes additive and repeatable.
- Preserve trace correlation and accurately distinguish transport success from downstream application failure. Respect `LANGFUSE_CAPTURE_CONTENT` and `ORCH_LOG_CONTENT`; never put credentials or real user content in tests, documentation, or commits. Keep diagnostic content capture consistent with the configured controls.
- Do not hardcode environment-specific URLs, credentials, server IDs, local paths, or certificate files. Keep TLS verification enabled. Do not upgrade dependencies or change pinned Agent Framework versions without a task-specific reason and compatibility checks.

## Development and verification

- Inspect the working tree before editing and preserve unrelated changes. Keep changes focused; avoid unnecessary rewrites.
- Base gateway and A2A protocol changes on observed responses or the relevant primary specifications. Distinguish locally reproduced behavior, mock verification, and live deployment verification; do not claim a remote failure is fixed without evidence.
- Run focused tests and then the appropriate project checks. The default suite is `.venv/bin/python -m pytest -q`; PostgreSQL integration tests require `TEST_DATABASE_URL` pointing to a disposable database. Explain skipped checks and external dependencies.
- Update the relevant documentation when behavior, configuration, compatibility or operations change.

## Development logs

For each user request that results in a repository change, create a new Markdown file under `docs/devlogs/` before committing. Codex names its files `codex-devlog-<n>.md`, using the next unused number. Other coding agents use a recognizable agent name in the same pattern. Use one log per request; add more only if the work needs separate records. Do not overwrite an existing log.

Each log should record the date, request and observed evidence, implementation decisions and affected areas, checks performed and results, and unresolved issues or verification needed. Be concise and factual. Never include secrets, personal information, confidential content, raw enterprise logs, or fabricated results. Include the devlog in the same commit as the work it describes when a commit is requested.
