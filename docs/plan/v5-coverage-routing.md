# V5 coverage-aware research routing

## Problem

The parallel limit is an upper bound, not a request for corroboration. The original single routing decision can select one resource, so the research executor is never entered even when other sources may be relevant.

## Approach

1. Preserve the initial harness decision and its argument preparation. When it is an invocation and the configured resource limit exceeds one, ask a separately instructed coverage harness for a structured coverage assessment using the question, conversation, eligible resource descriptions and initial selection.
2. The assessment identifies whether independent corroboration would materially help, estimates coverage of the initial plan, and scores additional candidate relevance. These are **uncalibrated model judgments**, not statistical probabilities or proof of source quality.
3. Apply configurable thresholds deterministically. For research-recommended questions, a low estimated coverage expands the selection with valid, distinct-source candidates above the relevance threshold, up to the resource cap. If coverage is high but fewer than the configured minimum sources were selected, try to add enough qualifying sources to reach that minimum. If no suitable alternative exists, proceed with an explicit progress message.
4. Preserve the initial selection, never invent arguments in application code, reject unknown or duplicate IDs and same-server alternatives, validate each added candidate against its discovered MCP schema, and run the existing whole-plan validation before invocation. Do not automatically retry any downstream operation.
5. Record the assessment as its own Langfuse generation with thresholds, coverage estimate, selection and rejection reasons; emit console diagnostics and meaningful progress. Respect the existing content capture controls.
6. If the assessment fails, times out or returns invalid structured output, disclose this in progress and continue with the original validated routing decision. Never claim that corroboration took place. Setting the existing resource limit to 1 disables the assessment.

## Verification and limits

Test low/high coverage, minimum source target, irrelevant and invalid candidates, duplicate sources, no candidates, invalid assessment, trace metadata, resource caps, and the existing single-resource path. Model selection and self-scores require calibration against representative labeled requests and live gateway tests; thresholds are heuristics, not confidence guarantees. This assessment predicts coverage before downstream calls; it does not inspect retrieved evidence or launch a second wave after results arrive. This is still one parallel wave, not autonomous sequential research.
