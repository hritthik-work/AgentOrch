"""Build and consume the native MAF workflow for one conversational turn."""

from agent_framework import WorkflowBuilder

from app.connectors.gateway import GatewayError

from .executors.entry import create_entry
from .executors.invocation import create_clarification, create_invocation
from .executors.routing import create_routing
from .executors.validation import create_validation
from .registry import ResourceRegistry
from .schemas import TurnContext


def build(gateway, router, model, history, root):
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
        async for event in graph.run(
            TurnContext(query=query, history=history), stream=True
        ):
            if event.type == "executor_invoked":
                yield {"type": "progress", "detail": event.executor_id}
            elif event.type in ("output", "intermediate"):
                yield event.data
            elif event.type in ("failed", "executor_failed", "error"):
                details = event.details
                if details and details.error_type == "GatewayError":
                    raise GatewayError(details.message)
                raise GatewayError(
                    f"Workflow failed during {event.executor_id or 'execution'}"
                )

    return run
