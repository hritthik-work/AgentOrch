from typing import Any, Literal
from pydantic import BaseModel, Field


class Resource(BaseModel):
    resource_id: str
    name: str
    description: str = ""
    protocol: Literal["chat", "mcp", "a2a"]
    resource_type: str
    gateway_id: str
    capabilities: list[str] = Field(default_factory=list)
    input_schema: dict[str, Any] = Field(default_factory=dict)
    eligible: bool = True
    available: bool = True
    synthetic: bool = False


class RouteDecision(BaseModel):
    intent: str
    action: Literal["invoke", "clarify", "no_match"]
    resource_id: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    reason: str


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None


class ChatResponse(BaseModel):
    session_id: str
    response: str
    execution_id: str
    selected_resource: str | None = None
    status: str = "completed"
    events: list[str] = Field(default_factory=list)
