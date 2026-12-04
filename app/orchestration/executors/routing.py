import json

from agent_framework import WorkflowContext, executor

from app.connectors.gateway import metrics
from app.connectors.langfuse import content, observation, report, routing_cost
from app.orchestration import diagnostics
from app.orchestration.config import max_parallel_resources
from app.orchestration.schemas import Decision, RoutedTurn, TurnContext


def create_routing(router, model, root):
    @executor(id="route")
    async def route(turn: TurnContext, ctx: WorkflowContext[RoutedTurn]):
        routing_input = {
            "history": turn.history,
            "query": turn.query,
            "resources": [r.candidate() for r in turn.resources.values()],
            "max_parallel_resources": max_parallel_resources(),
        }
        diagnostics.event(
            "routing.started",
            model=model,
            candidate_ids=[r.id for r in turn.resources.values()],
            history_messages=len(turn.history),
            sensitive={"query": turn.query, "history": turn.history},
        )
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
            try:
                decision = Decision.model_validate_json(result.text)
            except ValueError as exc:
                diagnostics.event(
                    "routing.invalid_response",
                    error_type=type(exc).__name__,
                    sensitive={"response": result.text},
                )
                raise
            diagnostics.event(
                "routing.decision",
                action=decision.action,
                resource_id=decision.resource_id or None,
                argument_keys=list(decision.arguments),
                selected_resources=[item.resource_id for item in decision.invocations],
                sensitive={
                    "reason": decision.reason,
                    "arguments": decision.arguments,
                    "query": decision.query,
                },
            )
            await ctx.send_message(RoutedTurn(turn, decision))

    return route
