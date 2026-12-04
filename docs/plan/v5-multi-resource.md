# V5: bounded multi-resource research

## Goal

For a question that benefits from several independent sources, let the routing harness select up to a configurable maximum of five discovered resources. Validate the complete plan before invoking any resource, call independent resources concurrently, then synthesize an answer that attributes evidence and identifies failures or conflicts. Keep the existing single-resource path for simple questions and compatibility.

## Design

- The MAF workflow remains the runtime: discovery, routing, validation, then mutually exclusive single-resource or bounded research executor. The research executor uses Python async concurrency for the selected independent connector calls; it does not create a separate workflow engine or autonomous loop.
- Add typed invocation entries to the existing decision. Reject unknown, duplicate, disallowed or over-limit selections and invalid MCP arguments before any call. The model cannot pick arbitrary URLs or escape the discovered registry. The cap applies to downstream resource calls, not the routing or synthesis model calls.
- Run selected calls concurrently with per-call timeouts and the existing overall request deadline. Preserve each source's result and references; distinguish errors and application failures. Do not retry uncertain operations. Synthesize only from successful responses and report partial failures; fail clearly when none succeed. Preserve provenance without inventing citations. A synthesis failure must be reported, not silently claim a complete comparison.
- Move harness construction to `app/agents/`, and application prompt text to `app/prompts/`. Keep compatibility imports for callers.
- Cache eligible discovery snapshots per native chat session in memory with a configurable TTL, bounded number of sessions, and synchronized refresh. Stateless OpenAI-compatible calls do not share session state. Expired entries are not used when refresh fails; discovery category failures are not cached. Permissions and inventory can change inside the TTL, so the gateway remains the enforcement point. Each worker has its own cache; restarting loses it.
- Expose configuration for multi-resource enablement, maximum parallel resources (hard cap five), and cache TTL. Existing upstream authorization and tool policy still apply. Unannotated tools are not necessarily read-only; enable access and concurrency only for permitted gateway resources.
- Keep per-resource and synthesis trace observations, progress events, response provenance and failure details; do not log raw user content unless configured.

## Verification

Use mock gateway tests for bounded concurrency, validation before invocation, partial/all failures, source attribution, cache hit/expiry and concurrent refresh. Run the existing test suite. Validate model selection quality, live protocol compatibility, latency, cost and gateway behavior separately in the enterprise environment.

## Deferred

Cross-process shared cache, durable checkpoints, safe automatic retries, dependent multi-step plans, distributed rate limits, and an authenticated refresh control are not provided by this iteration. No assumption is made that multiple retrieved sources agree or are trustworthy.
