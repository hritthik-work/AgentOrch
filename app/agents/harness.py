"""Restricted framework harnesses for routing and coverage assessment."""

import json

from agent_framework import create_harness_agent
from agent_framework.openai import OpenAIChatCompletionClient

from app.orchestration.schemas import CoverageAssessment, Decision
from app.prompts.coverage import COVERAGE_INSTRUCTIONS
from app.prompts.routing import ROUTING_INSTRUCTIONS


class RoutingHarness:
    """Dispatch separate structured tasks to harnesses with focused instructions."""

    def __init__(self, router, assessor):
        self.router = router
        self.assessor = assessor

    async def run(self, prompt, **kwargs):
        task = json.loads(prompt).get("task")
        agent = self.assessor if task == "assess_coverage" else self.router
        return await agent.run(prompt, **kwargs)


def harness(client, model):
    chat = OpenAIChatCompletionClient(async_client=client, model=model)
    options = {
        "disable_compaction": True,
        "disable_file_memory": True,
        "disable_mode": True,
        "disable_todo": True,
        "disable_web_search": True,
        "disable_tool_auto_approval": True,
    }
    router = create_harness_agent(
        chat,
        name="resource_router",
        harness_instructions=ROUTING_INSTRUCTIONS
        + json.dumps(Decision.model_json_schema())
        + ". Provide a short user-facing reason or clarification question. Never invent sources.",
        **options,
    )
    assessor = create_harness_agent(
        chat,
        name="coverage_assessor",
        harness_instructions=COVERAGE_INSTRUCTIONS
        + json.dumps(CoverageAssessment.model_json_schema()),
        **options,
    )
    return RoutingHarness(router, assessor)
