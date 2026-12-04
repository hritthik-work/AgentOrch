"""Messages passed between the native workflow executors."""

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field


class Invocation(BaseModel):
    resource_id: str
    arguments: dict = Field(default_factory=dict)
    query: str = ""


class Decision(BaseModel):
    action: Literal["invoke", "clarify"]
    resource_id: str = ""
    arguments: dict = Field(default_factory=dict)
    query: str = ""
    reason: str
    invocations: list[Invocation] = Field(default_factory=list, max_length=5)


@dataclass
class TurnContext:
    query: str
    history: list[dict]
    session_id: str | None = None
    resources: dict = field(default_factory=dict)


@dataclass
class RoutedTurn:
    context: TurnContext
    decision: Decision
