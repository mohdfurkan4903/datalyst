import re
from collections.abc import Iterator

from datalyst.catalog.named_tables.name_index import NameIndex, name_index
from datalyst.catalog.named_tables.wording import (
    columns_written_after,
    is_called_a_column,
    is_called_a_table,
    is_mentioned,
)
from datalyst.core.models import DataSchema

# A column shared by more tables than this says little about which one is meant.
MAX_TABLES_PER_COLUMN = 3

_WORD = re.compile(r"\w+")
_PATH = re.compile(r"\w+(?:\.\w+)+")


def named_tables(schema: DataSchema, text: str, *, certain: bool = False) -> list[str]:
    """Tables a user names themselves, in the order they are mentioned: by their own
    name, or by a column whose name can't be an ordinary word (``net_amt``,
    ``netAmt``) or is called a column ("the posted column").
    ``certain`` leaves out names that may be ordinary words in a question
    ("orders" but not "orders table", "use orders" or "public.orders")."""
    index = name_index(schema)
    text = text.lower()
    by_table_name = _named_by_table(index, text, certain)
    by_column_name = _named_by_column(index, text)
    return list(dict.fromkeys([*by_table_name, *by_column_name]))


def _named_by_table(index: NameIndex, text: str, certain: bool) -> Iterator[str]:
    for word in _words(text):
        same_name = index.tables.get(word, [])
        qualified = [name for name in same_name if is_mentioned(name.lower(), text)]
        if qualified:
            yield from qualified
        elif same_name and (not certain or _is_surely_a_table(word, text, index)):
            yield from same_name
    # Names that are not one plain word ("Order Details", "sales-2024").
    for name in index.odd_tables:
        if is_mentioned(name, text):
            yield from index.tables[name]


def _is_surely_a_table(word: str, text: str, index: NameIndex) -> bool:
    if word in index.distinctive or is_called_a_table(word, text):
        return True
    same_name = set(index.tables[word])
    return any(
        same_name.intersection(index.columns.get(column, ()))
        for column in columns_written_after(word, text)
    )


def _named_by_column(index: NameIndex, text: str) -> Iterator[str]:
    for word in _words(text):
        tables = _tables_with_column(index, word)
        if tables and (word in index.distinctive or is_called_a_column(word, text)):
            yield from tables
    # MongoDB's "address.city".
    for path in _PATH.findall(text):
        for name in _path_endings(path):
            yield from _tables_with_column(index, name)
    for name in index.odd_columns:
        if is_mentioned(name, text):
            yield from _tables_with_column(index, name)


def _tables_with_column(index: NameIndex, column: str) -> list[str]:
    owners = index.columns.get(column, [])
    return owners if len(owners) <= MAX_TABLES_PER_COLUMN else []


def _words(text: str) -> list[str]:
    return list(dict.fromkeys(_WORD.findall(text)))


def _path_endings(path: str) -> list[str]:
    """ "orders.address.city" also names "address.city"."""
    parts = path.split(".")
    return [".".join(parts[start:]) for start in range(len(parts) - 1)]
