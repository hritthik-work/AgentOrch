"""Ask the harness to assess whether the provisional route needs corroboration."""

import asyncio
import json

from app.connectors.gateway import GatewayError, metrics
from app.connectors.langfuse import content, observation, report, routing_cost
from app.orchestration import diagnostics
from app.orchestration.config import (
    max_parallel_resources,
    minimum_research_sources,
    research_threshold,
)
from app.orchestration.coverage import expand_plan
from app.orchestration.executors.validation import validate_plan
from app.orchestration.schemas import CoverageAssessment, RoutedTurn


async def assess(turn, router, model, root):
    if turn.decision.action != "invoke" or max_parallel_resources() == 1:
        return turn.decision, None
    # A malformed initial route must be rejected by the normal validation executor.
    try:
        validate_plan(RoutedTurn(turn.context, turn.decision.model_copy(deep=True)))
    except GatewayError:
        return turn.decision, None
    request = {
        "task": "assess_coverage",
        "query": turn.context.query,
        "history": turn.context.history,
        "resources": [
            resource.candidate() for resource in turn.context.resources.values()
        ],
        "initial_decision": turn.decision.model_dump(),
        "max_parallel_resources": max_parallel_resources(),
        "minimum_research_sources": minimum_research_sources(),
        "coverage_threshold": research_threshold("RESEARCH_COVERAGE_THRESHOLD", 0.8),
        "relevance_threshold": research_threshold("RESEARCH_RELEVANCE_THRESHOLD", 0.5),
    }
    try:
        with observation(
            root,
            "routing.coverage_assessment",
            as_type="generation",
            model=model,
            input=content(request),
        ) as span:
            routing_cost.set(None)
            async with asyncio.timeout(30):
                result = await router.run(
                    json.dumps(request),
                    options={"response_format": {"type": "json_object"}},
                )
            if span:
                report(
                    span.update,
                    output=content(result.text),
                    **metrics(
                        getattr(result, "usage_details", None), routing_cost.get()
                    ),
                )
            assessment = CoverageAssessment.model_validate_json(result.text)
            decision, details = expand_plan(turn, assessment)
            if span:
                report(span.update, metadata=details)
        diagnostics.event("routing.coverage_assessed", **details)
        return decision, details
    except Exception as exc:  # noqa: BLE001 - fall back to the original plan
        diagnostics.event(
            "routing.coverage_assessment_failed", error_type=type(exc).__name__
        )
        return turn.decision, {
            "assessment_failed": True,
            "error_type": type(exc).__name__,
        }
