from enum import StrEnum
from typing import TypedDict

from langchain_core.messages import BaseMessage

from datalyst.agent.prompts import join_sections
from datalyst.catalog import Candidates
from datalyst.catalog.query_tables import Asked
from datalyst.core.models import DataSchema, QueryResult


class ErrorKind(StrEnum):
    REFUSED = "refused"
    UNSAFE = "unsafe"
    SCHEMA = "schema"
    REPEATED_ROWS = "repeated_rows"
    SPLIT_GROUPS = "split_groups"
    DROPPED_VALUES = "dropped_values"
    FILTER_FROM_NOTE = "filter_from_note"
    WRONG_LEVEL = "wrong_level"
    MISSING_NEIGHBOURS = "missing_neighbours"
    EXECUTION = "execution"
    UNREACHABLE = "unreachable"


class AgentState(TypedDict, total=False):
    """What is known about a question so far. Each step returns what it adds."""

    question: str
    conversation: str
    instructions: str  # what the user said about how to answer, earlier or saved
    earlier_queries: list[str]  # of this chat
    memories: str
    named: list[str]  # tables the user named
    unknown: list[str]  # names the user used that the database doesn't have
    catalog: DataSchema

    rewritten_question: str | None
    search_terms: list[str]

    candidates: Candidates
    selecting: bool  # there are so many candidates that the model has to choose
    selected: list[str]

    # What the model is shown of the database.
    tables: list[str]
    schema: str
    context: str

    messages: list[BaseMessage]
    query: str | None
    result: QueryResult | None
    error: str | None
    error_kind: ErrorKind | None
    attempts: int
    rechecked: list[ErrorKind]  # what the model was asked to think over
    noted: bool  # the message only said how to answer later questions

    healed: bool  # the catalog was read again after a query failed
    heal_schema: str | None  # how the tables of the failed query look now


def asked_for(state: AgentState) -> Asked:
    candidates = state["candidates"]
    by_user = join_sections(state["question"], state.get("instructions"))
    return Asked(
        by_user,
        candidates.glossary,
        candidates.examples,
        state.get("earlier_queries") or [],
    )


def said_before(state: AgentState) -> str:
    """What the user said before this message: saved memories and the chat."""
    return join_sections(state.get("memories"), state.get("conversation"))
