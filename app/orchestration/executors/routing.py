import json

from agent_framework import WorkflowContext, executor

from app.connectors.gateway import metrics
from app.connectors.langfuse import content, observation, report, routing_cost
from app.orchestration.schemas import Decision, RoutedTurn, TurnContext


def create_routing(router, model, root):
    @executor(id="route")
    async def route(turn: TurnContext, ctx: WorkflowContext[RoutedTurn]):
        routing_input = {
            "history": turn.history,
            "query": turn.query,
            "resources": [r.candidate() for r in turn.resources.values()],
        }
        with observation(
            root,
            "routing",
            as_type="generation",
            model=model,
            input=content(routing_input),
        ) as span:
            routing_cost.set(None)
            result = await router.run(
                json.dumps(routing_input),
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
            await ctx.send_message(
                RoutedTurn(turn, Decision.model_validate_json(result.text))
            )

    return route
