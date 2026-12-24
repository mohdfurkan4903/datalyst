import hashlib
import json
import time
from collections.abc import Sequence
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from datalyst.core.exceptions import LLMError
from datalyst.core.models import (
    Column,
    LLMDataPolicy,
    LLMUsage,
    QueryResult,
    Table,
    TableDescription,
)
from datalyst.enrichment.description_evidence import render_evidence
from datalyst.enrichment.description_reply import parse_description
from datalyst.llm.messages import message_text

# WARNING: another version makes every table be described again.
PROMPT_VERSION = 2
COLUMNS_PER_CALL = 80

SYSTEM_PROMPT = """\
You document database tables for business analysts who will ask questions in plain \
English. Using only the evidence given, write:
- for the table: one or two sentences saying what one row represents and what the \
table is used for;
- for every listed column: a short description of what it means, including units and \
encodings (for example "amount in cents", "date stored as text in YYYYMMDD format");
- for columns holding short codes, the likely meaning of each code, using the table \
name, related tables and how often each code appears (for example "status: O likely \
open, P likely paid, S likely shipped, X likely cancelled");
- synonyms business users might use for the table and for each column;
- up to three example questions an analyst would ask, about totals, trends, rankings \
or comparisons, not about one specific id.

Say "likely" when a meaning is an educated guess. Describe every listed column and \
do not invent columns. \
Reply with one JSON object and nothing else, in exactly this shape:
{"description": "...", "synonyms": ["..."], "example_questions": ["..."],
 "columns": {"<column name>": {"description": "...", "synonyms": ["..."]}}}"""

MISSING_PROMPT = """

Your previous answer skipped these columns: {columns}. Describe them now, in the \
same JSON shape."""

RETRY_PROMPT = """\
That reply could not be used: {error}
Reply again with only the JSON object in the requested shape."""


def describe(
    llm: BaseChatModel,
    table: Table,
    incoming: Sequence[str],
    policy: LLMDataPolicy,
    sample: QueryResult | None = None,
    model_name: str = "",
) -> tuple[TableDescription, list[LLMUsage]]:
    """``incoming`` are the columns of other tables that point to this one."""
    descriptions: list[TableDescription] = []
    usage: list[LLMUsage] = []
    for columns in _in_batches(table.columns):
        evidence = render_evidence(table, columns, incoming, policy, sample)
        names = [column.name for column in columns]
        description, calls = _ask(llm, evidence, names, model_name)
        usage += calls
        missing = [name for name in names if name not in description.columns]
        if missing:
            reminder = MISSING_PROMPT.format(columns=", ".join(missing))
            addition, calls = _ask(llm, evidence + reminder, missing, model_name)
            usage += calls
            description.columns.update(addition.columns)
        descriptions.append(description)

    whole = descriptions[0]
    for description in descriptions[1:]:
        whole.columns.update(description.columns)
    return whole, usage


def _in_batches(columns: list[Column]) -> list[list[Column]]:
    """At least one batch, as a table without known columns is described too."""
    starts = range(0, max(len(columns), 1), COLUMNS_PER_CALL)
    return [columns[start : start + COLUMNS_PER_CALL] for start in starts]


def _ask(
    llm: BaseChatModel, evidence: str, columns: list[str], model_name: str
) -> tuple[TableDescription, list[LLMUsage]]:
    """Gives the model a second chance if its first reply can't be used."""
    messages: list[BaseMessage] = [SystemMessage(SYSTEM_PROMPT), HumanMessage(evidence)]
    first_reply, first_usage = _call(llm, messages, model_name)
    try:
        return parse_description(first_reply, columns), [first_usage]
    except ValueError as e:
        complaint = RETRY_PROMPT.format(error=e)

    messages += [AIMessage(first_reply), HumanMessage(complaint)]
    second_reply, second_usage = _call(llm, messages, model_name)
    try:
        return parse_description(second_reply, columns), [first_usage, second_usage]
    except ValueError as e:
        raise LLMError(f"Unusable description from the model: {e}") from e


def _call(
    llm: BaseChatModel, messages: list[BaseMessage], model_name: str
) -> tuple[str, LLMUsage]:
    started = time.perf_counter()
    try:
        response = llm.invoke(messages)
    except Exception as e:
        raise LLMError(f"Describing failed: {e}") from e
    tokens = getattr(response, "usage_metadata", None) or {}
    usage = LLMUsage(
        purpose="describe_table",
        model=model_name,
        input_tokens=tokens.get("input_tokens"),
        output_tokens=tokens.get("output_tokens"),
        duration_ms=round((time.perf_counter() - started) * 1000),
    )
    return message_text(response), usage


def description_key(
    table: Table, incoming: Sequence[str], policy: LLMDataPolicy, model: str
) -> str:
    """Changes when a table should be described again."""
    # WARNING: these keys are saved. Another order or form of the parts makes
    # every table be described again.
    foreign_keys = sorted(
        (link.column, link.references_table, link.references_column)
        for link in table.foreign_keys
    )
    parts = [
        PROMPT_VERSION,
        table.qualified_name,
        table.kind,
        table.description,
        policy,
        model,
        sorted(incoming),
        foreign_keys,
        table.primary_key,
        *(_column_key(column, policy) for column in table.columns),
    ]
    return hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()


def _column_key(column: Column, policy: LLMDataPolicy) -> list[Any]:
    profile = column.profile
    values_are_sent = policy != LLMDataPolicy.NAMES
    return [
        column.name,
        column.data_type,
        column.description,
        profile.semantic_type if profile else None,
        profile.format if profile else None,
        sorted(column.sample_values) if values_are_sent else None,
    ]
