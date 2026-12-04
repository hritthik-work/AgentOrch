"""Apply heuristic coverage and relevance thresholds to a validated routing plan."""

from app.connectors.gateway import GatewayError
from app.orchestration.config import (
    max_parallel_resources,
    minimum_research_sources,
    research_threshold,
)
from app.orchestration.executors.validation import validate_plan
from app.orchestration.schemas import Decision, Invocation, RoutedTurn


def source_group(resource):
    # Different MCP tools on the same server are not treated as corroboration.
    return f"mcp:{resource.server}" if resource.kind == "mcp" else resource.id


def expand_plan(turn, assessment):
    """Return an expanded copy and a non-sensitive explanation of the decision."""
    initial = turn.decision.model_copy(deep=True)
    validate_plan(RoutedTurn(turn.context, initial))
    selected = (
        list(initial.invocations)
        if initial.invocations
        else [
            Invocation(
                resource_id=initial.resource_id,
                arguments=initial.arguments,
                query=initial.query,
            )
        ]
    )
    maximum = max_parallel_resources()
    coverage_threshold = research_threshold("RESEARCH_COVERAGE_THRESHOLD", 0.8)
    relevance_threshold = research_threshold("RESEARCH_RELEVANCE_THRESHOLD", 0.5)
    minimum = minimum_research_sources()
    selected_ids = {item.resource_id for item in selected}
    groups = {
        source_group(turn.context.resources[item.resource_id]) for item in selected
    }
    low_coverage = assessment.coverage_score < coverage_threshold
    expand = (
        assessment.research_recommended
        and len(selected) < maximum
        and (low_coverage or len(groups) < minimum)
    )
    added, rejected = [], []
    if expand:
        for candidate in sorted(
            assessment.candidates, key=lambda item: item.relevance, reverse=True
        ):
            resource = turn.context.resources.get(candidate.resource_id)
            reason = None
            if candidate.relevance < relevance_threshold:
                reason = "below_relevance_threshold"
            elif candidate.resource_id in selected_ids:
                reason = "already_selected"
            elif resource is None:
                reason = "unavailable"
            elif source_group(resource) in groups:
                reason = "same_source_group"
            else:
                proposed = Invocation(
                    resource_id=candidate.resource_id,
                    arguments=candidate.arguments,
                    query=candidate.query,
                )
                try:
                    validate_plan(
                        RoutedTurn(
                            turn.context,
                            Decision(
                                action="invoke",
                                resource_id=proposed.resource_id,
                                arguments=proposed.arguments,
                                query=proposed.query,
                                reason="coverage assessment",
                            ),
                        )
                    )
                except GatewayError:
                    reason = "invalid_invocation"
            if reason:
                rejected.append(
                    {"resource_id": candidate.resource_id if resource else "<unavailable>", "reason": reason}
                )
                continue
            selected.append(proposed)
            selected_ids.add(candidate.resource_id)
            groups.add(source_group(resource))
            added.append(candidate.resource_id)
            if len(selected) >= maximum or (
                not low_coverage and len(groups) >= minimum
            ):
                break
    if len(selected) > 1:
        initial.resource_id, initial.arguments, initial.query = "", {}, ""
        initial.invocations = selected
    details = {
        "research_recommended": assessment.research_recommended,
        "coverage_score": assessment.coverage_score,
        "coverage_threshold": coverage_threshold,
        "relevance_threshold": relevance_threshold,
        "min_sources": minimum,
        "source_group_count": len(groups),
        "minimum_met": len(groups) >= minimum,
        "candidate_scores": [
            {"resource_id": item.resource_id, "relevance": item.relevance}
            for item in assessment.candidates if item.resource_id in turn.context.resources
        ],
        "low_coverage": low_coverage,
        "initial_count": len(selected) - len(added),
        "selected": [item.resource_id for item in selected],
        "added": added,
        "rejected": rejected,
        "score_type": "uncalibrated_model_estimate",
    }
    return initial, details
