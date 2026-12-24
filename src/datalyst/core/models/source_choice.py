from typing import Literal

from pydantic import BaseModel, Field

from datalyst.core.models.results import AnalysisResult


class SourceChoice(BaseModel):
    """A data source a question can go to, as shown to the person asking."""

    id: int
    name: str
    kind: str


class SourceExample(BaseModel):
    """A saved example to suggest, and the source it is about."""

    id: int
    question: str
    source: SourceChoice


class RoutedAnswer(BaseModel):
    type: Literal["answer"] = "answer"
    source: SourceChoice
    answer: AnalysisResult


class SourceSuggestion(BaseModel):
    """It isn't clear which source a question belongs to, so nothing was run."""

    type: Literal["suggestion"] = "suggestion"
    question: str
    # The best guess. None when nothing seems to match.
    source: SourceChoice | None = None
    alternatives: list[SourceChoice] = Field(default_factory=list)
