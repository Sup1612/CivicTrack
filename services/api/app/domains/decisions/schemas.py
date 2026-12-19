"""OWNER: M3. Answers of the decision routes that are not a DecisionCard."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class RunAccepted(BaseModel):
    decision_id: UUID
    status: Literal["running"] = "running"
