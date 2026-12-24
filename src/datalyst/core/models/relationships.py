from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from datalyst.core.models.tables import ColumnRef


class RelationshipOrigin(StrEnum):
    DECLARED = "declared"
    INFERRED = "inferred"
    HUMAN = "human"


class InferredRelationship(BaseModel):
    child: ColumnRef
    parent: ColumnRef
    confidence: float
    evidence: dict[str, Any] = Field(default_factory=dict)


class Containment(BaseModel):
    sampled: int
    matched: int

    @property
    def ratio(self) -> float:
        return self.matched / self.sampled if self.sampled else 0.0
