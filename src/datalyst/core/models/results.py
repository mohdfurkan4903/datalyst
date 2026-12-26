from typing import Any

from pydantic import BaseModel, Field, field_serializer

from datalyst.core.models.json_cells import json_cell


class QueryResult(BaseModel):
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool = False  # rows are missing, or long values are cut
    more_rows: bool = False  # rows are missing
    values_cut: bool = False  # long values are cut
    elapsed_ms: float = 0.0
    trace_id: str | None = None

    @field_serializer("rows", when_used="json")
    def _json_rows(self, rows: list[list[Any]]) -> list[list[Any]]:
        return [[json_cell(value) for value in row] for row in rows]


class AnalysisResult(BaseModel):
    id: int | None = None
    source: str | None = None
    question: str
    query: str | None = None
    # What the rows show, in plain English. None when that is off or didn't work.
    text: str | None = None
    result: QueryResult | None = None
    error: str | None = None
    attempts: int = 0
    tables: list[str] = Field(default_factory=list)
    rewritten_question: str | None = None
    trace_id: str | None = None
    duration_ms: float = 0.0
    conversation_id: int | None = None
    memory_notes: list[str] = Field(default_factory=list)
    # The message only said how to answer later questions of this chat.
    noted: bool = False

    @property
    def success(self) -> bool:
        return self.result is not None and self.error is None
