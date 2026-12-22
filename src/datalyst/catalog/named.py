"""Tables a user names themselves, in a question or an instruction.

Search ranks tables by how well they match, so a table named in an earlier
message ("use cust_addr for the country") or in a saved definition could be
missing from what the model sees. Tables found here are always shown to it."""

import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from datalyst.catalog.search import tokenize
from datalyst.core.models import DataSchema

MAX_NAMED = 12
# A column shared by more tables than this says little about which one is meant.
MAX_TABLES_PER_COLUMN = 3

_IDENTIFIER = re.compile(r"\w+")
_DOTTED = re.compile(r"\w+(?:\.\w+)*")
_PATH = re.compile(r"\w+(?:\.\w+)+")
_INNER_CAPITAL = re.compile(r"[a-z0-9][A-Z]")
_TABLE = r"(?:table|view|collection|sheet)"
_COLUMN = r"(?:column|field)"
_POINTED_AT = (
    r"(?:use|using|take|refer to|look (?:in|at)|(?:is|are|stored|found|kept|comes?) "
    r"(?:in|from))"
)
_NAME = r"[\"'`\[]?([\w.]+)"
_SAID_TO_EXIST = [
    re.compile(
        rf"\b(?:{_TABLE}|{_COLUMN}|{_POINTED_AT}) (?:the )?{_NAME}", re.IGNORECASE
    ),
    re.compile(rf"([\w.]+)[\"'`\]]? (?:{_TABLE}|{_COLUMN})\b", re.IGNORECASE),
    # "take the country from cust_addr"
    re.compile(
        r"\b(?:take|get|use|read|pull)\b[^.;\n]{0,60}?\bfrom (?:the )?" + _NAME,
        re.IGNORECASE,
    ),
]


@dataclass
class _Index:
    schema: DataSchema
    tables: dict[str, list[str]]
    columns: dict[str, list[str]]
    distinctive: set[str]
    # Names that are neither one word nor a dotted path: looked for one by one.
    odd_tables: list[str]
    odd_columns: list[str]
    known: set[str]
    full: set[str]


_latest: _Index | None = None


def _index(schema: DataSchema) -> _Index:
    """Built once per schema: a question looks through many messages, and a big
    database has a hundred thousand columns."""
    global _latest
    index = _latest
    if index is None or index.schema is not schema:
        index = _latest = _build_index(schema)
    return index


def _build_index(schema: DataSchema) -> _Index:
    tables: dict[str, list[str]] = defaultdict(list)
    columns: dict[str, list[str]] = defaultdict(list)
    distinctive: set[str] = set()
    for table in schema.tables:
        tables[table.name.lower()].append(table.qualified_name)
        if _is_distinctive(table.name):
            distinctive.add(table.name.lower())
        for column in table.columns:
            columns[column.name.lower()].append(table.qualified_name)
            if _is_distinctive(column.name):
                distinctive.add(column.name.lower())
    schemas = {table.schema_name.lower() for table in schema.tables}
    return _Index(
        schema=schema,
        tables=dict(tables),
        columns=dict(columns),
        distinctive=distinctive,
        odd_tables=[n for n in tables if not _IDENTIFIER.fullmatch(n)],
        odd_columns=[n for n in columns if not _DOTTED.fullmatch(n)],
        known={*tables, *columns, *schemas},
        full={table.qualified_name.lower() for table in schema.tables},
    )


def named_tables(schema: DataSchema, text: str, *, certain: bool = False) -> list[str]:
    """Tables named in the text, in the order they are mentioned: by their own
    name, or by a column whose name can't be an ordinary word (``net_amt``,
    ``netAmt``) or is called a column ("the posted column").
    ``certain`` leaves out names that may be ordinary words in a question
    ("orders" but not "orders table", "use orders" or "public.orders")."""
    index = _index(schema)
    tables, columns, distinctive = index.tables, index.columns, index.distinctive
    lowered = text.lower()
    words = list(dict.fromkeys(_IDENTIFIER.findall(lowered)))
    by_table: list[str] = []
    by_column: list[str] = []
    for word in words:
        same_name = tables.get(word, [])
        if same_name:
            qualified = [n for n in same_name if _mentions(lowered, n.lower())]
            if (
                qualified
                or not certain
                or word in distinctive
                or _said(lowered, word, _TABLE, _POINTED_AT)
                or _with_a_column(lowered, word, columns, same_name)
            ):
                by_table.extend(qualified or same_name)
        owners = columns.get(word, [])
        if (
            owners
            and len(owners) <= MAX_TABLES_PER_COLUMN
            and (word in distinctive or _said(lowered, word, _COLUMN))
        ):
            by_column.extend(owners)
    # Names that are not one plain word ("Order Details", "sales-2024").
    for name in index.odd_tables:
        if _mentions(lowered, name):
            by_table.extend(tables[name])
    # Likewise columns, such as MongoDB's "address.city".
    paths = [p for path in _PATH.findall(lowered) for p in _suffixes(path)]
    for name in [*paths, *(n for n in index.odd_columns if _mentions(lowered, n))]:
        if not _IDENTIFIER.fullmatch(name):
            owners = columns.get(name, [])
            if len(owners) <= MAX_TABLES_PER_COLUMN:
                by_column.extend(owners)
    return list(dict.fromkeys([*by_table, *by_column]))


def tables_to_show(
    schema: DataSchema,
    question: str,
    earlier: Sequence[str] = (),
    memories: Sequence[str] = (),
    limit: int = MAX_NAMED,
    questions: Sequence[str] = (),
) -> list[str]:
    """Named tables, the most binding first: this question, then the instructions
    of the chat (``earlier``) from the latest back, then saved memories closest to
    the question, then the chat's other ``questions``."""
    found: dict[str, None] = {}
    asked = [question, *reversed(questions)]
    told = [*reversed(earlier), *closest_first(memories, question)]
    for text in (question, *told, *asked[1:]):
        # A question is also searched, and the model picks from what is found;
        # only a certain name may overrule it.
        for name in named_tables(schema, text, certain=text in asked):
            found.setdefault(name)
        if len(found) >= limit:
            break
    return list(found)[:limit]


def unknown_names(schema: DataSchema, text: str) -> list[str]:
    """Names the user calls a table or column that this database doesn't have.
    Only names that can't be ordinary words, so a question is never misread."""
    index = _index(schema)
    known, full = index.known, index.full
    unknown: dict[str, None] = {}
    for pattern in _SAID_TO_EXIST:
        for match in pattern.finditer(text):
            name = match.group(1).strip(".")
            lowered = name.lower()
            if lowered in known or lowered in full or not _is_distinctive(name):
                continue
            # "orders.net_amt", "public.orders.net_amt": every part must exist.
            if all(part in known for part in lowered.split(".")):
                continue
            if _is_defined_here(text, match):
                continue
            unknown.setdefault(name)
    return list(unknown)


def closest_first(memories: Sequence[str], question: str) -> list[str]:
    words = set(tokenize(question))
    return sorted(memories, key=lambda m: -len(words & set(tokenize(m))))


def _suffixes(path: str) -> list[str]:
    """ "orders.address.city" also names "address.city"."""
    parts = path.split(".")
    return [".".join(parts[i:]) for i in range(len(parts) - 1)]


def _is_distinctive(name: str) -> bool:
    return "_" in name.strip("_") or bool(_INNER_CAPITAL.search(name))


def _is_defined_here(text: str, match: re.Match) -> bool:
    """The user makes the name up: "add a column net_rev = ...", "column net_rev
    as total minus fee"."""
    return bool(
        re.match(
            r"[\"'`\]]?\s*(?:=|:|as\b|is\b|means\b)",
            text[match.end(1) :],
            re.IGNORECASE,
        )
        or re.search(
            r"\b(?:add|name|call|create|new|show|named|called)\b[^.;,]{0,20}$",
            text[: match.start(1)],
            re.IGNORECASE,
        )
    )


def _said(text: str, word: str, kind: str, before: str | None = None) -> bool:
    """The word is called one: "table x", "the x table", "use x"."""
    leading = f"(?:{kind}|{before})" if before else kind
    return bool(
        re.search(rf"\b(?:{leading} (?:the |our )?{word}|{word} {kind})\b", text)
    )


def _with_a_column(
    text: str, table: str, columns: dict[str, list[str]], names: list[str]
) -> bool:
    """The table is written with one of its columns: "ledger.amount"."""
    return any(
        set(columns.get(column, ())) & set(names)
        for column in re.findall(rf"(?<![\w.]){re.escape(table)}\.(\w+)", text)
    )


def _mentions(text: str, name: str) -> bool:
    return name in text and bool(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text))
