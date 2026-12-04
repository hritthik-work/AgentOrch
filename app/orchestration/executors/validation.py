import jsonschema
from agent_framework import WorkflowContext, executor
from referencing import Registry

from app.connectors.gateway import GatewayError
from app.connectors.langfuse import content, observation, report
from app.orchestration import diagnostics
from app.orchestration.schemas import RoutedTurn


def create_validation(root):
    @executor(id="validate")
    async def validate(turn: RoutedTurn, ctx: WorkflowContext[RoutedTurn, dict]):
        decision = turn.decision
        with observation(
            root, "validation", input=content(decision.model_dump())
        ) as span:
            if decision.action == "invoke":
                resource = turn.context.resources.get(decision.resource_id)
                if (
                    not resource
                    or resource.kind not in ("model", "mcp", "a2a")
                    or resource.name == "enterprise-orchestrator"
                ):
                    diagnostics.event(
                        "validation.rejected",
                        action=decision.action,
                        resource_id=decision.resource_id,
                        reason="unavailable_or_unsupported",
                    )
                    raise GatewayError("Routing selected an unavailable resource")
                if resource.kind == "mcp":
                    try:
                        validator = jsonschema.validators.validator_for(resource.schema)
                        validator.check_schema(resource.schema)
                        validator(resource.schema, registry=Registry()).validate(
                            decision.arguments
                        )
                    except jsonschema.exceptions.ValidationError as exc:
                        diagnostics.event(
                            "validation.rejected",
                            resource_id=resource.id,
                            reason="invalid_arguments",
                            sensitive={"detail": exc.message},
                        )
                        raise GatewayError(
                            "Routing produced invalid tool arguments"
                        ) from exc
                    except jsonschema.exceptions.SchemaError as exc:
                        diagnostics.event(
                            "validation.rejected",
                            resource_id=resource.id,
                            reason="invalid_schema",
                        )
                        raise GatewayError("Tool has an invalid input schema") from exc
                elif decision.arguments:
                    diagnostics.event(
                        "validation.rejected",
                        resource_id=resource.id,
                        reason="unexpected_arguments",
                    )
                    raise GatewayError("Unexpected invocation arguments")
                await ctx.yield_output(
                    {
                        "type": "progress",
                        "detail": decision.reason,
                        "resource": resource.id,
                    }
                )
            diagnostics.event(
                "validation.accepted",
                action=decision.action,
                resource_id=decision.resource_id or None,
            )
            if span:
                report(
                    span.update,
                    output=content(
                        {"action": decision.action, "resource_id": decision.resource_id}
                    ),
                )
            await ctx.send_message(turn)

    return validate
