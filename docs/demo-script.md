# AgentOrch V5 — stakeholder demo script

**Suggested duration:** 18–22 minutes, plus questions.

**Audience:** business and technology stakeholders, solution architects, and engineering leads.

**Objective:** explain the architecture and execution context, demonstrate available gateway resources, and show how to inspect an execution in Langfuse.

> **Presenter note:** This script describes the current V5 implementation. Resource selection is model-driven and live services can fail. Rehearse the prompts against the target environment and replace bracketed placeholders with approved, non-sensitive examples. Never describe a proposed feature, mock test or recording as a successful live invocation.

## Before the session

### Prepare the environment

1. Check out the `demo` branch on the demo laptop and install the project dependencies. Confirm the local PostgreSQL database, LiteLLM gateway and Langfuse are reachable, and any corporate CA bundle is configured.
2. Confirm `.env` has the correct routing model and the intended limits. The following are example settings; use the values approved for the demonstration:

   ```dotenv
   MAX_PARALLEL_RESOURCES=5
   RESEARCH_COVERAGE_THRESHOLD=0.8
   RESEARCH_RELEVANCE_THRESHOLD=0.5
   RESEARCH_MIN_SOURCES=2
   REGISTRY_CACHE_TTL_SECONDS=300
   ```

3. Run `python run.py`. Open Chainlit at `http://127.0.0.1:8501`, the API documentation at `http://127.0.0.1:8000/docs`, and the configured Langfuse project. Sign in to Chainlit.
4. Review `http://127.0.0.1:8000/discovery` and `http://127.0.0.1:8000/registry`. Confirm the target model, Sinequa Global Search, Bing tool and A2A agent are actually visible and eligible. Discovery is the broader inventory; the registry contains eligible resources. Availability can differ between environments.
5. Rehearse the multi-source prompt and save its trace ID. Verify that `research.invoke.*` observations actually represent the claimed resources and, if presenting parallelism, that their timestamps overlap. Prepare a successful A2A prompt **only if the agent owner confirms a supported request and it works in rehearsal**.
6. Use approved test topics, documents and personal-data handling. Check whether prompts, answers or internal metadata can be shown to the audience. Close credential-bearing windows, terminals and `.env` files before screen sharing. `LANGFUSE_CAPTURE_CONTENT` defaults to `true`; verify the project's access, retention and content policy before showing traces.

### Prepare recordings and backup material

- **Optional recording A — architecture:** a short screen capture of the [stakeholder architecture diagram](v5-stakeholder-architecture.md), or keep the diagram open as a static fallback.
- **Optional recording B — successful MCP and multi-source run:** record a real, approved rehearsal showing the prompt, progress, answer, source IDs and corresponding trace. Do not record real personal or confidential content unless approved.
- **Optional recording C — A2A behavior:** use a genuine successful rehearsal if available. Otherwise prepare an approved example of the actual downstream error, clearly labeled as a failure. The previously observed Foundry response reported an application-level planner/handoff failure; it is not evidence of a successful business answer.

These recordings are preparation suggestions; they are not files included with the project. If a live step fails, say so, then show a labeled recording only if you have one. Never switch silently from live execution to a recording.

## Suggested run of show

| Time | Segment | Show |
| --- | --- | --- |
| 0:00–1:30 | Opening and problem | Chainlit home page |
| 1:30–5:00 | Architecture and execution context | Architecture diagram |
| 5:00–7:00 | Resource discovery and controls | `/discovery`, `/registry`, and limits |
| 7:00–12:30 | Live chat examples | General question, MCP search, MCP + web |
| 12:30–15:00 | A2A example | Live supported request or labeled recording |
| 15:00–18:30 | Observability | Langfuse trace and workflow progress |
| 18:30–20:00 | Boundaries and close | Summary and next steps |

Adjust the timing to the meeting. Each section below includes words to use, what to show, and a backup cue.

---

## 1. Opening — 1½ minutes

**Show:** Chainlit home page. Avoid showing previous conversations unless they are approved demo data.

**Say:**

> “AgentOrch is a small orchestration layer that sits between a user and capabilities exposed through our LiteLLM gateway. Instead of requiring the user to know the exact API, it uses the conversation and the descriptions of available resources to select a suitable model, MCP tool or A2A agent.”
>
> “For a research-style question, it can select several eligible resources, invoke them in one bounded parallel round, and use a model to compare the returned material. I’ll show the path a request takes and how we can inspect it.”

**Transition:** “First, here is how the parts fit together.”

## 2. Architecture and execution context — 3½ minutes

**Show:** the [V5 stakeholder architecture](v5-stakeholder-architecture.md), starting with the component diagram. If Mermaid rendering is unavailable, show the prepared architecture recording or describe the same flow using the component table.

**Say while pointing to the diagram:**

> “Chainlit is the user interface. FastAPI hosts the chat endpoints. Inside the application, Microsoft Agent Framework runs the workflow: it loads context and the eligible registry, asks a restricted routing harness for a selection, and validates that selection before invoking anything.”
>
> “All routing-model and downstream AI-resource calls go through LiteLLM. The downstream capability can be a model, an MCP tool such as search, or an A2A agent. PostgreSQL stores backend conversation state and Chainlit keeps separate records for its display history. Langfuse receives observations when configured.”

**Show:** the request-flow diagram on the same page.

**Say:**

> “For the native chat endpoint, the session ID lets the backend load prior messages. The registry caches eligible resources per chat for a limited time. On a cache miss or expiry it discovers resources again through the gateway.”
>
> “The initial harness proposes a route. If more than one resource is permitted, a separate coverage assessment can propose additional relevant candidates. The workflow validates the full selection, invokes the resources, and, for a multi-source run, asks the model to synthesize the returned evidence.”

**Emphasize:**

> “Five is a maximum, not a promise that every question invokes five resources. The coverage and relevance scores are model estimates, not calibrated probabilities. The current implementation performs one parallel round; it does not inspect results and then autonomously launch a second research wave.”

**Recording cue:** If the live environment is not ready, show recording A or the static diagram now. Label it as a prepared walkthrough.

## 3. Discovery, policy and security — 2 minutes

**Show:** a sanitized view of `/discovery` and `/registry`. Do not expose server URLs, identifiers or descriptions that are not approved for the audience.

**Say:**

> “Discovery tells us what the gateway exposes. The registry shows what the orchestrator currently considers eligible. The two lists can differ: visibility is not the same as eligibility or a guarantee that an invocation will succeed.”
>
> “Before calling MCP, the application checks the resource ID and validates arguments against its discovered schema. Destructive hints are excluded. Under the current policy, unannotated tools can be eligible, but an absent annotation does not prove that a tool is read-only. Gateway permissions therefore remain an important control.”
>
> “Chainlit has basic local password authentication. The FastAPI endpoints are currently unauthenticated and the launcher binds them locally; this is a single-operator demo, not a finished multi-user security model. TLS verification remains enabled, including when a corporate CA bundle is configured.”

**If asked about data:**

> “Langfuse content capture defaults to on in this implementation. It can include prompts, context, tool inputs and outputs, so access and retention must be appropriate for the environment. We can disable the application’s explicit content capture with configuration, but that is not a universal redaction guarantee for other services.”

**Do not show:** `.env`, bearer tokens, database credentials or raw production records.

## 4. Live example A — general question — 1 minute

**Show:** start a fresh Chainlit chat.

**Enter:**

```text
Explain what an MCP tool is in two sentences.
```

**Say while it runs:**

> “This is a simple question. The harness can choose a single model instead of using the full parallel limit.”

**Point out:** the actual progress and answer. Do not promise a particular route: if additional resources were chosen, show the selection and say the routing is model-driven.

## 5. Live example B — MCP search — 2 minutes

**Enter:**

```text
Search Sinequa for documents about [approved topic]. Summarize the most relevant results and cite the available sources.
```

**Say before submitting:**

> “Here I’m asking for an enterprise search. The tool must first be eligible in the registry; the workflow then validates its input before calling it through LiteLLM.”

**Show:** the selected resource, the response label, and any references actually returned. For an MCP result, the application asks the configured model to produce an attributed answer; if synthesis fails it can show the original result with a clear label.

**Say:**

> “This is the orchestrator’s response based on the tool result. The references are only as complete as the downstream result, so important claims still need source review.”

**If no result:** inspect the eligibility and progress rather than claiming a search happened. If needed, show the clearly labeled MCP portion of recording B.

## 6. Live example C — MCP plus web research — 3½ minutes

**Enter:**

```text
Research [approved Alstom topic] using both Sinequa enterprise documents and Bing public web search. Compare the results, cite the available sources, and identify disagreements or gaps.
```

**Say:**

> “This request explicitly asks for two perspectives. The first route is a proposal; the coverage assessment can add relevant eligible candidates within the configured limit. The workflow validates the complete plan before making calls.”

**Show:**

1. Chainlit progress, including the coverage check and selected resources.
2. Whether the research executor consulted multiple resources and whether any were unavailable.
3. The answer’s **Sources consulted** section and the references actually returned.

**Say after observing the result:**

> “The answer is generated from the results returned by the successful resources. The model is instructed to identify differences and uncertainty; it does not independently prove that every source is correct or independent.”

**If only one resource is used:**

> “This run did not select multiple resources. I’ll inspect the coverage assessment rather than describe this as a cross-source comparison.”

Show the trace during section 8 or, if prepared, explicitly switch to the labeled multi-source recording B. Selection and relevance scores are model judgments, and an eligible tool may still be rejected or not selected.

## 7. Live example D — MCP plus A2A — 2½ minutes

**Precondition:** use only an agent capability and request confirmed by its owner and successfully rehearsed. The discovered card alone may be too generic to establish the agent’s internal input contract.

**If the capability is confirmed, enter:**

```text
Use [approved MCP source] and [confirmed A2A agent] to investigate [agent-supported task]. Compare their available results and identify any gaps or conflicts.
```

**Show:** the actual selected resources and A2A invocation if they occur. In Langfuse, later verify `research.invoke.a2a` for a multi-source run, or `invoke.a2a` for a single-source run.

**Say:**

> “A2A is the interface to another agent. The workflow sends the selected request through the gateway. A completed A2A transport task means a response arrived; we still need to inspect whether the agent’s application-level work succeeded.”

**If the agent returns an error:**

> “The endpoint returned an application-level failure, so we don’t have a valid answer from this agent. The orchestrator reports it and records the diagnostic; the downstream agent owner needs to investigate the internal failure.”

**Recording cue:** If no supported A2A request is available, do not present an unverified success. Show recording C only if prepared, label whether it is a successful or failed run, and explain the limitation.

## 8. Observability in Langfuse — 3½ minutes

**Show:** return to a live or clearly labeled recorded multi-source run. Copy the trace ID from the Chainlit Orchestrator step and open that trace in the correct Langfuse project. Traces are exported asynchronously and may take time to appear.

**Say:**

> “This trace follows the request through our application. We can inspect the initial route, the coverage assessment, the validated selection, downstream invocations and synthesis. Each observation is evidence of what actually happened in this run.”

**Walk through:**

1. **`routing`** — show the initial selection and, only if approved, relevant input/output.
2. **`routing.coverage_assessment`** — show `research_recommended`, the coverage estimate, thresholds, candidate scores, selected/added resources and rejection reasons. Explain that the numbers are uncalibrated model estimates made **before** retrieval.
3. **`validation`** — show the final selected IDs and explain that the workflow validates the plan before invocation.
4. **`research.invoke.*`** — identify each selected resource and status. Compare timestamps if they actually overlap; only then say the calls ran concurrently in the demonstrated trace.
5. **`research.synthesis`** — show that the model received the collected results and produced the response. Point out failures, truncation or missing references if present.
6. **Usage and cost** — show values only if they are present. Missing measurements are unknown, not zero. The routing, assessment and synthesis model calls are additional to the downstream-resource limit.

**Say:**

> “The application injects trace context into gateway requests, but end-to-end propagation through every downstream service has not yet been verified. A trace confirms the recorded execution, not the factual correctness of an answer.”

**Recording cue:** If the trace is delayed or the network fails, say that explicitly and show the trace portion of recording B, if prepared and approved.

## 9. Close — 1½ minutes

**Say:**

> “Today’s implementation brings gateway discovery, context-aware routing, validation, bounded parallel invocation and source-aware synthesis into one workflow. It also gives us traceable stages for diagnosing the path taken.”
>
> “The key remaining work is to validate real model selection and gateway behavior, calibrate the coverage heuristics against representative questions, verify downstream trace propagation, and establish the security and operational controls needed beyond a local single-user demo.”

**Offer questions.** If stakeholders ask for later capabilities, distinguish them from the current implementation: dependent multi-step research, automatic retries, durable workflow resume and shared cross-worker caching are not currently implemented.

## Troubleshooting during the demo

| What happens | What to check or say |
| --- | --- |
| A tool is in `/discovery` but absent from `/registry` | Check eligibility warnings, schema and policy. A cached session snapshot may remain until its TTL expires. |
| Only one source is selected | Inspect `routing.coverage_assessment`: research recommendation, thresholds, candidate scores, rejection reasons and any assessment failure. The limit is not a minimum. |
| One source fails | Identify the unavailable source in progress and the final answer. Do not describe it as corroboration. |
| A2A says completed but the agent reports failure | Transport completion and downstream analysis success are separate. Share a sanitized error code or diagnostic fingerprint with the agent owner. |
| Trace is missing | Check Langfuse configuration and project, the trace ID, exporter logs and asynchronous ingestion delay. Do not claim telemetry was delivered solely because the health endpoint is up. |
| TLS fails | Verify the configured corporate CA bundle and network access; do not disable certificate verification. |
| Database or UI history fails | Confirm PostgreSQL is available and startup schema migration completed. The separate element-storage warning is not by itself a PostgreSQL chat-history failure. |
