from typing import Never

from agent_framework import WorkflowContext, executor

from app.connectors.langfuse import content, observation, report
from app.orchestration.schemas import RoutedTurn


def create_invocation(kind, gateway, root):
    @executor(id=kind)
    async def invoke(turn: RoutedTurn, ctx: WorkflowContext[Never, dict]):
        decision, context = turn.decision, turn.context
        resource = context.resources[decision.resource_id]
        query = (decision.query or context.query) if kind == "a2a" else context.query
        with observation(
            root,
            f"invoke.{kind}",
            as_type="generation" if kind == "model" else "tool",
            metadata={"resource": resource.id},
            model=resource.name if kind == "model" else None,
            input=content(
                {
                    "query": query,
                    "arguments": decision.arguments,
                    "history": context.history if kind == "model" else None,
                }
            ),
        ) as span:
            answer, references = [], []
            async for event, value in gateway.invoke(
                resource,
                decision.arguments,
                query,
                context.history,
            ):
                if event == "metrics" and span:
                    report(span.update, **value)
                if event == "delta":
                    answer.append(value)
                elif event == "references":
                    references.extend(value)
                await ctx.yield_output({"type": event, "value": value})
            if span:
                report(
                    span.update,
                    output=content(
                        {"answer": "".join(answer), "references": references}
                    ),
                )

    return invoke


def create_clarification():
    @executor(id="clarify")
    async def clarify(turn: RoutedTurn, ctx: WorkflowContext[Never, dict]):
        await ctx.yield_output({"type": "delta", "value": turn.decision.reason})

    return clarify
