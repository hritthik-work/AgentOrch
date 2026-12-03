"""Messages passed between the native workflow executors."""

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field


class Decision(BaseModel):
    action: Literal["invoke", "clarify"]
    resource_id: str = ""
    arguments: dict = Field(default_factory=dict)
    query: str = ""
    reason: str


@dataclass
class TurnContext:
    query: str
    history: list[dict]
    resources: dict = field(default_factory=dict)


@dataclass
class RoutedTurn:
    context: TurnContext
    decision: Decision
