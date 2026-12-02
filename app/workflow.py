"""Small graph-based workflow using Microsoft Agent Framework executors."""
from dataclasses import dataclass, field
from uuid import uuid4

from agent_framework import Executor, WorkflowBuilder, WorkflowContext, handler


@dataclass
class Request:
    text: str
    session_id: str
    execution_id: str = field(default_factory=lambda: str(uuid4()))
    events: list[str] = field(default_factory=list)


class EntryExecutor(Executor):
    @handler
    async def handle(self, request: Request, ctx: WorkflowContext[Request, Request]) -> Request:
        request.events.append("entry.started")
        return request


class ResponseExecutor(Executor):
    @handler
    async def handle(self, request: Request, ctx: WorkflowContext[Request, dict]) -> dict:
        request.events.append("workflow.completed")
        return {"text": "Orchestrator is initialized. Configure gateway discovery to enable routing.",
                "session_id": request.session_id, "execution_id": request.execution_id,
                "events": request.events}


def build_workflow():
    entry, response = EntryExecutor(id="entry"), ResponseExecutor(id="response")
    return WorkflowBuilder(start_executor=entry, output_from=[response]).add_edge(entry, response).build()


async def run_workflow(text: str, session_id: str) -> dict:
    result = await build_workflow().run(Request(text=text, session_id=session_id))
    outputs = result.get_outputs()
    if not outputs:
        raise RuntimeError("MAF workflow completed without emitting an output")
    return outputs[-1] if isinstance(outputs, list) else outputs
