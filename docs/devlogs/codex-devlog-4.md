# Codex development log 4

Date: 2026-12-04

## Request and evidence

The user reported that setting the parallel resource limit to five still produced a single-source answer and requested threshold-based research routing with trace visibility. Inspection confirmed that the limit was only a maximum; the routing harness could select one resource without any coverage assessment. No sanitized live trace was available during implementation.

## Changes

- Added a separately instructed coverage-assessment harness and a structured, pre-retrieval assessment of the initial selection, candidate relevance and whether corroboration is useful.
- Added configurable coverage/relevance thresholds and a minimum research source-group target. Application code preserves the initial selection, filters alternatives by threshold, source group, registry eligibility, argument schema and the existing resource cap, then runs whole-plan validation before invocation.
- Added a `routing.coverage_assessment` observation, structured selection diagnostics, and progress messages for expansion, unmet targets and assessment failure. The existing single-resource path remains the fallback when assessment is unavailable.
- Added a coverage-routing plan and updated stakeholder, operational and observability documentation. Scores are explicitly described as uncalibrated model estimates; the assessment does not inspect retrieved results or trigger a second research wave.

## Verification and remaining work

- Ran focused Ruff checks and the full local Python test suite: 65 passed, 2 skipped. Skipped tests require a disposable PostgreSQL database.
- Tests cover threshold decisions, source grouping, schema validation, cap enforcement, failed/invalid assessment, unmet target, two focused harnesses, parallel execution and Langfuse export using an in-memory exporter.
- No live enterprise model, gateway, or Langfuse deployment was tested. Model self-scores require evaluation against representative labeled examples; multi-source selection is not guaranteed when the assessment fails or no qualifying alternatives exist.
