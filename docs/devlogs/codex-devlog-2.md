# Codex development log 2

Date: 2026-12-04

## Request and evidence

The user requested a separate v5 worktree, a plan and implementation for bounded multi-resource research, a prompts and agents structure, and per-chat discovery caching. The prior workflow invoked one selected resource and refreshed discovery for each turn.

## Changes

- Added the v5 design in `docs/plan/v5-multi-resource.md` and separated routing/synthesis prompts and harness construction into `app/prompts/` and `app/agents/` with compatibility imports.
- Added typed multi-resource decisions, whole-plan validation, and an MAF research executor that concurrently invokes up to five resources and synthesizes results. Partial failures, source identities, references and truncation are surfaced; no automatic replay is added.
- Added per-chat in-memory registry caching with TTL, bounded entries, synchronized refresh and no expired-snapshot fallback. Stateless compatibility API calls retain per-request discovery.
- Documented configuration, data flow, current scope and limitations. `MAX_PARALLEL_RESOURCES=1` retains single-resource selection; `REGISTRY_CACHE_TTL_SECONDS=0` disables caching.

## Verification and remaining work

- Ran focused Ruff checks and the complete Python test suite with the existing local environment: 54 passed, 2 skipped. PostgreSQL integration tests were skipped because no disposable database was configured.
- New mock tests exercise mixed MCP/A2A/model execution, concurrency, five-resource limit, preflight rejection, partial and complete failures, synthesis failure, per-resource timeout, caching, expiry and concurrent cache misses.
- No live enterprise gateway, Langfuse, Chainlit UI, PostgreSQL, or real model selection was verified from this worktree. Cross-worker cache coordination, dependent multi-step research, durable recovery and safe retries remain future work.
