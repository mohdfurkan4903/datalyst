import re

from datalyst.catalog.named_tables.name_index import NameIndex, name_index
from datalyst.catalog.named_tables.wording import (
    COLUMN,
    POINTED_AT,
    TABLE,
    is_distinctive,
)
from datalyst.core.models import DataSchema

_NAME = r"[\"'`\[]?([\w.]+)"
_SAID_TO_EXIST = [
    re.compile(rf"\b(?:{TABLE}|{COLUMN}|{POINTED_AT}) (?:the )?{_NAME}", re.IGNORECASE),
    re.compile(rf"([\w.]+)[\"'`\]]? (?:{TABLE}|{COLUMN})\b", re.IGNORECASE),
    # "take the country from cust_addr"
    re.compile(
        r"\b(?:take|get|use|read|pull)\b[^.;\n]{0,60}?\bfrom (?:the )?" + _NAME,
        re.IGNORECASE,
    ),
]
# "column net_rev as total minus fee", "net_rev = ..."
_DEFINED_AFTER = re.compile(r"[\"'`\]]?\s*(?:=|:|as\b|is\b|means\b)", re.IGNORECASE)
# "add a column net_rev"
_DEFINED_BEFORE = re.compile(
    r"\b(?:add|name|call|create|new|show|named|called)\b[^.;,]{0,20}$", re.IGNORECASE
)


def unknown_names(schema: DataSchema, text: str) -> list[str]:
    """Names the user calls a table or column that this database doesn't have.
    Only names that can't be ordinary words, so a question is never misread."""
    index = name_index(schema)
    unknown: dict[str, None] = {}
    for pattern in _SAID_TO_EXIST:
        for match in pattern.finditer(text):
            name = match.group(1).strip(".")
            if (
                is_distinctive(name)
                and not _exists(name.lower(), index)
                and not _is_made_up_here(text, match)
            ):
                unknown.setdefault(name)
    return list(unknown)


def _exists(name: str, index: NameIndex) -> bool:
    # "orders.net_amt", "public.orders.net_amt": every part must exist.
    return (
        index.knows(name)
        or name in index.qualified_tables
        or all(index.knows(part) for part in name.split("."))
    )


def _is_made_up_here(text: str, name: re.Match) -> bool:
    before, after = text[: name.start(1)], text[name.end(1) :]
    return bool(_DEFINED_AFTER.match(after) or _DEFINED_BEFORE.search(before))
