# Observability and Langfuse

AgentOrch uses the Langfuse Python SDK (v4) on top of OpenTelemetry. When `LANGFUSE_ENDPOINT`, `LANGFUSE_PUBLIC_KEY`, and `LANGFUSE_SECRET_KEY` are all configured, the API initializes a client, enables Agent Framework instrumentation, and exports spans through the SDK. Without all three settings, tracing is disabled and chat can still run. SDK export and initialization errors are best effort; check application and SDK logs when observations are missing.

## Trace structure

A native `/chat` request creates an active `chat` root observation; the OpenAI-compatible endpoint creates `chat.completions`. The workflow creates discovery, routing, validation and invocation child observations. With the parallel limit above one, an invocation route also produces `routing.coverage_assessment`, recording the pre-retrieval model-estimated coverage, candidate relevance, configured thresholds, selected resources and rejected candidates. The assessment uses a separate restricted harness and adds a model call. Its scores are not calibrated probabilities. Agent Framework can create additional OpenTelemetry spans under the active context. Native chat propagates the application session and execution IDs to observations, and sends the trace ID in the `session` event. Invocation observations record the selected resource, protocol, model where applicable, available usage and cost. Failed operations record error status; root output can contain a partial answer after an error.

The gateway connector and routing-model client inject W3C `traceparent`/`tracestate` headers into gateway requests. This permits downstream correlation only if LiteLLM and its services accept and propagate those headers and export into a compatible backend. Cross-service trace continuity has not been verified. Baggage is not intentionally injected by this application. Existing automatic instrumentation can create additional spans, so check for duplicates when adding instrumentation.

The trace exporter is configured to include OpenTelemetry spans rather than only Langfuse's default LLM span selection. Consequently, additional instrumented libraries may emit infrastructure spans. The current application does not configure a separate OpenTelemetry metrics or logs exporter; it does not guarantee every remote operation or distributed-service span is captured. Usage and cost are shown only when a downstream response reports them. The app does not invent missing values.

The API process also writes structured `orchestration` JSON lines to its console. These cover discovery category results, individual tool exclusion reasons, eligible candidate IDs, the routing action and selected ID, validation, invocation and response synthesis. `execution_id` matches the native chat session event; `workflow_id` identifies the workflow run, and `trace_id` links it to Langfuse when enabled. Startup discovery can have no execution ID. These application logs are not automatically exported as OpenTelemetry logs.

Normal diagnostic logs omit questions, history, generated reasons and argument values. Set `ORCH_LOG_CONTENT=true` before startup only when those details are needed in console logs; this can expose confidential data in log files. This switch is separate from `LANGFUSE_CAPTURE_CONTENT` and does not change Langfuse content capture.

## Content and privacy

`LANGFUSE_CAPTURE_CONTENT` defaults to `true`: application observations can include the user question, conversation history, eligible resource descriptions and schemas, routing decision, tool arguments and query, answer and references. Agent Framework sensitive-data instrumentation is also enabled in this mode. This can send confidential enterprise data to the configured Langfuse project. Review its access controls, residency, retention, encryption, data classification, and deletion policy before using real data; gateway logging is separately controlled.

Set `LANGFUSE_CAPTURE_CONTENT=false` to omit content from the application's explicit observation inputs/outputs and disable Agent Framework sensitive-data capture. This is not a universal redaction guarantee for independently instrumented libraries or external services. Telemetry metadata, resource identifiers, errors and HTTP trace context can still be exported. Use SDK/collector masking and appropriate service configuration when stronger controls are needed.

## Verifying delivery

1. Confirm all three Langfuse connection settings point to the intended project and `LANGFUSE_CAPTURE_CONTENT` has the intended value; restart the API after changes.
2. Run one synthetic chat turn. Copy the trace ID from the `session` event or the Chainlit progress step, and search the corresponding Langfuse project. Check the root, discovery, routing, `routing.coverage_assessment`, validation and invocation, their timestamps, parent-child links and status. For multi-resource runs, inspect each `research.invoke.*` observation and `research.synthesis`.
3. Compare routing/model usage and cost against LiteLLM's actual response; absence means the gateway did not supply a value or it was not captured, not zero.
4. On Langfuse v4, use the Observations API v2 or UI for retrieval; older trace endpoints can return HTTP 410. Export is asynchronous and visibility may be delayed. A healthy endpoint and successful authentication alone do not prove ingestion.
5. Run `python -m pytest tests/test_telemetry.py -q` to check local span hierarchy and trace-context injection. This uses an in-memory exporter and does not prove live service ingestion.

Operational choices to review include content minimization and redaction, volume and sampling, retention, telemetry access, monitoring exporter failures and dropped spans, latency, pricing, cross-service propagation, and whether duplicate framework/model observations should be filtered. No per-request flush is performed; the SDK batches export and is shut down on API shutdown.
