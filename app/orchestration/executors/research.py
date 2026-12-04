"""Bounded concurrent resource execution inside the MAF workflow."""

import asyncio
import json
from typing import Never

from agent_framework import WorkflowContext, executor

from app.connectors.gateway import GatewayError
from app.connectors.langfuse import content, observation, report
from app.orchestration import diagnostics
from app.orchestration.schemas import RoutedTurn
from app.prompts.synthesis import MULTI_RESOURCE

MAX_RESULT_CHARS = 100_000
RESOURCE_TIMEOUT_SECONDS = 60


def create_research(gateway, model, root):
    @executor(id="research")
    async def research(turn: RoutedTurn, ctx: WorkflowContext[Never, dict]):
        async def invoke(item):
            resource = turn.context.resources[item.resource_id]
            query = (
                (item.query or turn.context.query)
                if resource.kind == "a2a"
                else turn.context.query
            )
            result = {
                "resource_id": resource.id,
                "kind": resource.kind,
                "status": "failed",
                "references": [],
            }
            diagnostics.event(
                "research.invocation.started",
                resource_id=resource.id,
                kind=resource.kind,
            )
            try:
                with observation(
                    root,
                    f"research.invoke.{resource.kind}",
                    as_type="generation" if resource.kind == "model" else "tool",
                    metadata={"resource": resource.id},
                    model=resource.name if resource.kind == "model" else None,
                    input=content({"query": query, "arguments": item.arguments}),
                ) as span:
                    chunks, raw, length, truncated = [], None, 0, False
                    async with asyncio.timeout(RESOURCE_TIMEOUT_SECONDS):
                        async for event, value in gateway.invoke(
                            resource, item.arguments, query, turn.context.history
                        ):
                            if event == "resource_error":
                                raise GatewayError(
                                    "Resource reported an application failure"
                                )
                            if event == "delta" and isinstance(value, str):
                                available = max(0, MAX_RESULT_CHARS - length)
                                chunks.append(value[:available])
                                length += len(value[:available])
                                truncated |= len(value) > available
                            elif event == "raw_result":
                                raw = value
                            elif event == "references":
                                result["references"].extend(
                                    ref
                                    for ref in value
                                    if ref not in result["references"]
                                )
                            elif event == "metrics" and span:
                                report(span.update, **value)
                    text = "".join(chunks)
                    if raw is not None:
                        encoded = json.dumps(raw, ensure_ascii=False, default=str)
                        truncated |= len(encoded) > MAX_RESULT_CHARS
                        text = encoded[:MAX_RESULT_CHARS]
                    if not text.strip():
                        raise GatewayError("Resource returned no answer")
                    result.update(status="completed", result=text, truncated=truncated)
                    if span:
                        report(span.update, output=content(result))
                diagnostics.event(
                    "research.invocation.completed",
                    resource_id=resource.id,
                    truncated=truncated,
                )
            except Exception as exc:  # noqa: BLE001 - isolate a failed parallel resource
                result["error"] = type(exc).__name__
                diagnostics.event(
                    "research.invocation.failed",
                    resource_id=resource.id,
                    error_type=type(exc).__name__,
                )
            return result

        items = turn.decision.invocations
        await ctx.yield_output(
            {
                "type": "progress",
                "detail": f"Consulting {len(items)} resources in parallel",
            }
        )
        results = await asyncio.gather(*(invoke(item) for item in items))
        succeeded = [r for r in results if r["status"] == "completed"]
        failed = [r for r in results if r["status"] != "completed"]
        for result in results:
            await ctx.yield_output(
                {
                    "type": "progress",
                    "detail": f"Resource {result['status']}",
                    "resource": result["resource_id"],
                }
            )
        if not succeeded:
            raise GatewayError("All selected resources failed or returned no answer")
        data = {
            "question": turn.context.query,
            "conversation": turn.context.history,
            "sources": results,
        }
        output = []
        try:
            with observation(
                root,
                "research.synthesis",
                as_type="generation",
                model=model,
                input=content(data),
            ) as span:
                async for event, value in gateway.invoke(
                    turn.context.resources[f"model:{model}"],
                    {},
                    json.dumps(data, ensure_ascii=False),
                    [{"role": "system", "content": MULTI_RESOURCE}],
                ):
                    if event == "delta":
                        output.append(value)
                    elif event == "metrics" and span:
                        report(span.update, **value)
                if not any(output):
                    raise GatewayError("Research synthesis returned no answer")
                if span:
                    report(span.update, output=content("".join(output)))
        except Exception as exc:
            diagnostics.event(
                "research.synthesis.failed", error_type=type(exc).__name__
            )
            raise GatewayError(
                "Unable to synthesize the available resource results"
            ) from exc
        sources = ", ".join(f"`{r['resource_id']}`" for r in succeeded)
        suffix = f"\n\nSources consulted: {sources}."
        if failed:
            suffix += (
                "\n\nUnavailable sources: "
                + ", ".join(f"`{r['resource_id']}`" for r in failed)
                + "."
            )
        if any(r["truncated"] for r in succeeded):
            suffix += "\n\nSome source results were truncated before synthesis."
        await ctx.yield_output({"type": "delta", "value": "".join(output) + suffix})
        refs = []
        for result in succeeded:
            refs.extend(ref for ref in result["references"] if ref not in refs)
        if refs:
            await ctx.yield_output({"type": "references", "value": refs})
        diagnostics.event(
            "research.completed", successful=len(succeeded), failed=len(failed)
        )

    return research
