"""Tables a user names themselves, in a question or an instruction.

Search ranks tables by how well they match, so a table named in an earlier
message ("use cust_addr for the country") or in a saved definition could be
missing from what the model sees. Tables found here are always shown to it."""

import re
from collections import defaultdict
from collections.abc import Sequence

from datalyst.catalog.search import tokenize
from datalyst.core.models import DataSchema

MAX_NAMED = 8
# A column shared by more tables than this says little about which one is meant.
MAX_TABLES_PER_COLUMN = 3

_IDENTIFIER = re.compile(r"\w+")


def named_tables(schema: DataSchema, text: str, *, certain: bool = False) -> list[str]:
    """Tables named in the text, in the order they are mentioned: by their own
    name, or by a column whose name can't be an ordinary word (``net_amt``).
    ``certain`` leaves out names that may be ordinary words in a question
    ("orders" but not "orders table" or "public.orders")."""
    tables: dict[str, list[str]] = defaultdict(list)
    columns: dict[str, list[str]] = defaultdict(list)
    for table in schema.tables:
        tables[table.name.lower()].append(table.qualified_name)
        for column in table.columns:
            columns[column.name.lower()].append(table.qualified_name)

    lowered = text.lower()
    words = list(dict.fromkeys(_IDENTIFIER.findall(lowered)))
    by_table: list[str] = []
    by_column: list[str] = []
    for word in words:
        same_name = tables.get(word, [])
        qualified = [n for n in same_name if _mentions(lowered, n.lower())]
        if qualified or not certain or "_" in word or _called_a_table(lowered, word):
            by_table.extend(qualified or same_name)
        owners = columns.get(word, [])
        if "_" in word and len(owners) <= MAX_TABLES_PER_COLUMN:
            by_column.extend(owners)
    # Names that are not one plain word ("Order Details", "sales-2024").
    for name, same_name in tables.items():
        if not _IDENTIFIER.fullmatch(name) and _mentions(lowered, name):
            by_table.extend(same_name)
    return list(dict.fromkeys([*by_table, *by_column]))


def tables_to_show(
    schema: DataSchema,
    question: str,
    earlier: Sequence[str] = (),
    memories: Sequence[str] = (),
    limit: int = MAX_NAMED,
) -> list[str]:
    """Named tables, the most binding first: this question, then the chat from
    its latest message back, then saved memories closest to the question."""
    words = set(tokenize(question))
    closest = sorted(memories, key=lambda m: -len(words & set(tokenize(m))))
    found: dict[str, None] = {}
    for text in (question, *reversed(earlier), *closest):
        # The question itself is also searched, and the model picks from what is
        # found; only a certain name may overrule it.
        for name in named_tables(schema, text, certain=text is question):
            found.setdefault(name)
        if len(found) >= limit:
            break
    return list(found)[:limit]


def _called_a_table(text: str, word: str) -> bool:
    return bool(re.search(rf"\b(?:table {word}|{word} (?:table|view))\b", text))


def _mentions(text: str, name: str) -> bool:
    return bool(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text))
