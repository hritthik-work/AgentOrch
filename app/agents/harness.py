"""Restricted harness used only to choose a validated workflow branch."""

import json

from agent_framework import create_harness_agent
from agent_framework.openai import OpenAIChatCompletionClient

from app.orchestration.schemas import Decision
from app.prompts.routing import ROUTING_INSTRUCTIONS


def harness(client, model):
    return create_harness_agent(
        OpenAIChatCompletionClient(async_client=client, model=model),
        disable_compaction=True,
        disable_file_memory=True,
        disable_mode=True,
        disable_todo=True,
        disable_web_search=True,
        disable_tool_auto_approval=True,
        harness_instructions=(
            ROUTING_INSTRUCTIONS
            + json.dumps(Decision.model_json_schema())
            + ". Provide a short user-facing reason or clarification question. Never invent sources."
        ),
    )
