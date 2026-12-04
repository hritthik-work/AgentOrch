"""Build and consume the native MAF workflow for one conversational turn."""

from agent_framework import WorkflowBuilder

from app.connectors.gateway import GatewayError

from . import diagnostics
from .executors.entry import create_entry
from .executors.invocation import create_clarification, create_invocation
from .executors.research import create_research
from .executors.routing import create_routing
from .executors.validation import create_validation
from .registry import ResourceRegistry
from .schemas import TurnContext


def build(gateway, router, model, history, root, session_id=None):
    registry = getattr(gateway, "registry", None) or ResourceRegistry(gateway)
    entry = create_entry(registry, model, root)
    route = create_routing(router, model, root)
    validate = create_validation(root)
    clarify = create_clarification()
    builder = (
        WorkflowBuilder(start_executor=entry, output_from="all")
        .add_edge(entry, route)
        .add_edge(route, validate)
    )
    builder.add_edge(
        validate, clarify, condition=lambda turn: turn.decision.action == "clarify"
    )
    builder.add_edge(
        validate,
        create_research(gateway, model, root),
        condition=lambda turn: (
            turn.decision.action == "invoke" and len(turn.decision.invocations) > 1
        ),
    )
    for kind in ("model", "a2a", "mcp"):

        def matches(turn, selected=kind):
            resource = turn.context.resources.get(turn.decision.resource_id)
            return (
                turn.decision.action == "invoke"
                and resource is not None
                and resource.kind == selected
            )

        builder.add_edge(
            validate, create_invocation(kind, gateway, root, model), condition=matches
        )
    graph = builder.build()

    async def run(query):
        tokens = diagnostics.start(root)
        diagnostics.event(
            "workflow.started",
            sensitive={"query": query, "history": history},
            history_messages=len(history),
        )
        outcome = "success"
        try:
            async for event in graph.run(
                TurnContext(query=query, history=history, session_id=session_id),
                stream=True,
            ):
                if event.type == "executor_invoked":
                    diagnostics.event("executor.started", executor=event.executor_id)
                    yield {"type": "progress", "detail": event.executor_id}
                elif event.type in ("output", "intermediate"):
                    if (
                        isinstance(event.data, dict)
                        and event.data.get("type") == "resource_error"
                    ):
                        outcome = "application_failure"
                    yield event.data
                elif event.type in ("failed", "executor_failed", "error"):
                    details = event.details
                    diagnostics.event(
                        "workflow.failed",
                        executor=event.executor_id,
                        error_type=getattr(details, "error_type", None),
                        sensitive={"message": getattr(details, "message", None)},
                    )
                    if details and details.error_type == "GatewayError":
                        raise GatewayError(details.message)
                    raise GatewayError(
                        f"Workflow failed during {event.executor_id or 'execution'}"
                    )
            diagnostics.event("workflow.completed", outcome=outcome)
        finally:
            diagnostics.reset(tokens)

    return run
