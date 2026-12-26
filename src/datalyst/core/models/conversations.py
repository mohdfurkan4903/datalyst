from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class HistoryEntry(BaseModel):
    id: int
    user_id: int | None = None
    source_id: int | None = None
    question: str
    rewritten_question: str | None = None
    tables: list[str] = Field(default_factory=list)
    sql: str | None = None
    status: str
    error: str | None = None
    text: str | None = None
    attempts: int = 0
    row_count: int | None = None
    duration_ms: int | None = None
    feedback: int | None = None
    feedback_note: str | None = None
    conversation_id: int | None = None
    trace_id: str | None = None
    created_at: datetime | None = None


class Turn(BaseModel):
    """An earlier exchange in a chat, as the agent sees it."""

    question: str
    query: str | None = None
    row_count: int | None = None
    preview: str | None = None
    declined: str | None = None
    noted: bool = False
    # An older or failed question, kept only for how it says to answer.
    guidance: bool = False


class Conversation(BaseModel):
    id: int
    user_id: int
    source_id: int
    title: str
    turns: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None


class MemoryOrigin(StrEnum):
    USER = "user"
    AGENT = "agent"


class Memory(BaseModel):
    id: int
    user_id: int
    source_id: int | None = None
    text: str
    origin: MemoryOrigin
    created_at: datetime | None = None
    updated_at: datetime | None = None
