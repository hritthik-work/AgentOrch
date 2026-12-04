"""Validate an entire routing plan before any resource is invoked."""

import jsonschema
from agent_framework import WorkflowContext, executor
from referencing import Registry

from app.connectors.gateway import GatewayError
from app.connectors.langfuse import content, observation, report
from app.orchestration import diagnostics
from app.orchestration.config import max_parallel_resources
from app.orchestration.schemas import Invocation, RoutedTurn


def validate_plan(turn):
    decision = turn.decision
    if decision.action == "clarify":
        (
            decision.resource_id,
            decision.arguments,
            decision.query,
            decision.invocations,
        ) = "", {}, "", []
        return
    if decision.invocations:
        if decision.resource_id or decision.arguments or decision.query:
            raise GatewayError("Routing returned conflicting invocation formats")
        items = decision.invocations
    else:
        items = [
            Invocation(
                resource_id=decision.resource_id,
                arguments=decision.arguments,
                query=decision.query,
            )
        ]
    if len(items) > max_parallel_resources():
        raise GatewayError("Routing selected more resources than the configured limit")
    ids = [item.resource_id for item in items]
    if len(set(ids)) != len(ids):
        raise GatewayError("Routing selected a resource more than once")
    for item in items:
        resource = turn.context.resources.get(item.resource_id)
        if (
            not resource
            or resource.kind not in ("model", "mcp", "a2a")
            or resource.name == "enterprise-orchestrator"
        ):
            raise GatewayError("Routing selected an unavailable resource")
        if resource.kind == "mcp":
            try:
                validator = jsonschema.validators.validator_for(resource.schema)
                validator.check_schema(resource.schema)
                validator(resource.schema, registry=Registry()).validate(item.arguments)
            except jsonschema.exceptions.ValidationError as exc:
                raise GatewayError("Routing produced invalid tool arguments") from exc
            except jsonschema.exceptions.SchemaError as exc:
                raise GatewayError("Tool has an invalid input schema") from exc
        elif item.arguments:
            raise GatewayError("Unexpected invocation arguments")
    if len(items) == 1:
        item = items[0]
        decision.resource_id, decision.arguments, decision.query = (
            item.resource_id,
            item.arguments,
            item.query,
        )
        decision.invocations = []
    else:
        decision.invocations = items


def create_validation(root):
    @executor(id="validate")
    async def validate(turn: RoutedTurn, ctx: WorkflowContext[RoutedTurn, dict]):
        decision = turn.decision
        with observation(
            root, "validation", input=content(decision.model_dump())
        ) as span:
            try:
                validate_plan(turn)
            except GatewayError as exc:
                diagnostics.event("validation.rejected", reason=str(exc))
                raise
            selected = [item.resource_id for item in decision.invocations] or (
                [decision.resource_id] if decision.resource_id else []
            )
            if selected:
                await ctx.yield_output(
                    {
                        "type": "progress",
                        "detail": decision.reason,
                        "resource": ", ".join(selected),
                    }
                )
            diagnostics.event(
                "validation.accepted", action=decision.action, resources=selected
            )
            if span:
                report(
                    span.update,
                    output=content({"action": decision.action, "resources": selected}),
                )
            await ctx.send_message(turn)

    return validate
