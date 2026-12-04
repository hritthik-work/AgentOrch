from agent_framework import WorkflowContext, executor

from app.connectors.gateway import GatewayError
from app.connectors.langfuse import content, observation, report
from app.orchestration import diagnostics
from app.orchestration.schemas import TurnContext


def create_entry(registry, model, root):
    @executor(id="discover")
    async def entry(turn: TurnContext, ctx: WorkflowContext[TurnContext, dict]):
        with observation(root, "gateway.discovery") as span:
            snapshot, cache_hit = await registry.get(turn.session_id)
            turn.resources = dict(snapshot.resources)
            diagnostics.event(
                "discovery.snapshot",
                model=model,
                eligible_resources=list(turn.resources),
                warnings=list(snapshot.warnings),
                cache_hit=cache_hit,
            )
            if span:
                report(
                    span.update,
                    output=content(
                        {
                            "resources": [
                                r.candidate() for r in snapshot.resources.values()
                            ],
                            "warnings": list(snapshot.warnings),
                        }
                    ),
                    metadata={
                        "eligible_count": len(turn.resources),
                        "warning_count": len(snapshot.warnings),
                    },
                )
            await ctx.yield_output(
                {
                    "type": "progress",
                    "detail": f"{len(turn.resources)} eligible resources ({'cached' if cache_hit else 'discovered'})",
                    "warnings": list(snapshot.warnings),
                }
            )
            if f"model:{model}" not in turn.resources:
                raise GatewayError(
                    f"Routing model {model!r} unavailable. Check ROUTING_MODEL, gateway model discovery and the warnings above."
                )
            await ctx.send_message(turn)

    return entry
