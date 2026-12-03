import jsonschema
from agent_framework import WorkflowContext, executor
from referencing import Registry

from app.connectors.gateway import GatewayError
from app.connectors.langfuse import content, observation, report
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
                    raise GatewayError("Routing selected an unavailable resource")
                if resource.kind == "mcp":
                    try:
                        validator = jsonschema.validators.validator_for(resource.schema)
                        validator.check_schema(resource.schema)
                        validator(resource.schema, registry=Registry()).validate(
                            decision.arguments
                        )
                    except jsonschema.exceptions.ValidationError as exc:
                        raise GatewayError(
                            "Routing produced invalid tool arguments"
                        ) from exc
                    except jsonschema.exceptions.SchemaError as exc:
                        raise GatewayError("Tool has an invalid input schema") from exc
                elif decision.arguments:
                    raise GatewayError("Unexpected invocation arguments")
                await ctx.yield_output(
                    {
                        "type": "progress",
                        "detail": decision.reason,
                        "resource": resource.id,
                    }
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
