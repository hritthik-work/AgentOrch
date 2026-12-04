# AgentOrch V5: architecture and research flow

**Purpose:** give stakeholders a clear view of how AgentOrch can consult several enterprise resources for one question and assemble an informed answer.

**Status:** this describes the V5 implementation in the `v5` worktree. The flow has been tested with mock resources; live enterprise gateway behavior, model selection, latency and costs still need validation.

## The architecture at a glance

```mermaid
flowchart TB
    U[User] --> UI[Chainlit chat]
    EXT[Other compatible clients] --> API[FastAPI hosting layer]
    UI -->|Question and session ID| API

    subgraph ORCH[AgentOrch — Microsoft Agent Framework]
        direction TB
        ENTRY[Entry and session context] --> REG[Eligible resource registry]
        REG --> ROUTE[Routing harness]
        ROUTE --> COVERAGE[Assess source coverage]
        COVERAGE --> VALIDATE[Validate selection and arguments]
        VALIDATE --> SINGLE[Single-resource path]
        VALIDATE --> RESEARCH[Parallel research path]
        VALIDATE --> CLARIFY[Ask for clarification]
        RESEARCH --> SYNTH[Compare results and synthesize answer]
    end

    API --> ENTRY
    REG -. Cache miss or expiry .-> GW[LiteLLM gateway]
    ROUTE -->|Routing model call| GW
    SINGLE -->|Selected resource| GW
    RESEARCH -->|Up to 5 independent calls| GW
    SYNTH -->|Synthesis model call| GW
    GW --> MCP[MCP tools]
    GW --> A2A[A2A agents]
    GW --> MODELS[Models and agent-model aliases]
    API <-->|Conversation state| DB[(PostgreSQL)]
    UI <-->|Chat display history| DB
    ORCH -. Execution traces .-> LF[Langfuse — optional]
    API -->|Answer, sources and progress| UI
```

All model, MCP and A2A calls pass through LiteLLM. The harness proposes a selection; the workflow validates it before invocation. The gateway and its execution key remain responsible for access to downstream services.

## How a multi-resource question is handled

```mermaid
flowchart TD
    A[1. Receive a question] --> B[2. Load conversation context]
    B --> C{Eligible registry cached for this chat?}
    C -->|Yes, within TTL| D[Use cached snapshot]
    C -->|No or expired| E[Discover through LiteLLM]
    D --> F[3. Harness selects relevant resources]
    E --> F
    F --> ASSESS[Assess coverage and relevant alternatives]
    ASSESS --> G{Decision}
    G -->|Information missing| H[Ask a clarification question]
    G -->|One resource| I[Invoke single-resource path]
    G -->|Multiple resources| J[4. Validate all selected IDs and tool arguments]
    J --> K[5. Invoke up to 5 independent resources concurrently]
    K --> L[6. Collect responses, references and failures]
    L --> M{Any usable results?}
    M -->|No| N[Report that the selected resources failed]
    M -->|Yes| O[7. Model compares available evidence and writes an answer]
    O --> P[8. Show answer, sources and any unavailable sources]
    I --> Q[Return single-resource response]
    H --> R[Return to user]
    N --> R
    P --> R
    Q --> R
```

For invocation routes with a resource limit above one, the pre-retrieval coverage assessment uses configurable coverage and relevance thresholds and a target of two source groups for research questions. These are uncalibrated model estimates, not objective confidence scores. The maximum is configured by `MAX_PARALLEL_RESOURCES` and cannot exceed five. A value of `1` restricts the workflow to one downstream resource. The routing and synthesis model calls are additional to that limit. The harness chooses how many resources to use; five calls are not made for every question.

## Example for a stakeholder walkthrough

A user asks: “What information is available about a topic across our enterprise documents and public sources?”

1. The harness receives the question, relevant conversation history and the eligible resource descriptions.
2. For an invocation, a separate coverage assessment estimates whether corroboration is useful and may add relevant eligible sources. These estimates are not calibrated probabilities. If appropriate resources are available, it may select an enterprise search tool, a web-search tool and an A2A agent. These are illustrative examples, not guaranteed selections or proof that every deployment has them.
3. The workflow checks the selected IDs and each MCP tool's arguments, then invokes the approved selection through LiteLLM in parallel.
4. The synthesis model compares the returned material and is instructed to call out disagreements, uncertainty and missing sources. The answer lists the successful resource IDs and includes returned references.
5. If one source fails, the answer notes that source as unavailable. If every source fails, or synthesis fails, the workflow reports an error instead of presenting a complete comparison.

The synthesis is model-generated. It can make mistakes and does not independently establish that a source is accurate or that citations support a claim. Users should review important sources and claims.

## Responsibilities and boundaries

| Component | Responsibility |
| --- | --- |
| Chainlit | Chat UI, sign-in, progress and display history. |
| FastAPI | Hosts the native chat and compatible model APIs; manages session-based chat requests. |
| MAF routing harness | Uses the question, context and eligible descriptions to propose one or more resources, or ask for clarification. |
| MAF validation and executors | Check the complete selection before execution, invoke the chosen branches and assemble results. |
| In-memory registry | Holds eligible gateway resources per native chat for a limited time. |
| LiteLLM | Gateway for discovery and AI-resource calls; applies its own access controls. |
| PostgreSQL | Stores backend conversation state and Chainlit's separate display records. |
| Langfuse | Receives traces and available usage/cost details when configured. |

## Operational considerations

- **Freshness:** native chat snapshots default to a five-minute TTL. A gateway change may not appear until the snapshot expires. Stateless OpenAI-compatible requests currently discover resources on each request. Each application process has its own in-memory cache.
- **Limits:** parallel resource calls have a 60-second per-call timeout, within a 120-second overall request timeout. Routing and synthesis add latency and cost. Source results above the configured code limit are truncated and disclosed in the answer.
- **Access and side effects:** unannotated MCP tools are eligible under the current policy, but an absent annotation does not mean a tool is read-only. Destructive hints are excluded; gateway permissions should restrict what the deployment may call.
- **Observability:** workflow progress and resource outcomes are logged; Langfuse receives trace observations when configured. Content capture and access to those traces must be configured for the environment.
- **Deployment boundary:** Chainlit has local password authentication, while the current FastAPI endpoints are unauthenticated. The current design is for a trusted local operator, not a completed multi-user production deployment.
- **Not yet included:** dependent multi-step research, automatic replay or retry of uncertain operations, durable workflow checkpoints, shared cross-worker cache and a separate verified ranking service.

For implementation detail, see [architecture and request flow](architecture.md), [connections](connections.md), and the [V5 plan](plan/v5-multi-resource.md).
