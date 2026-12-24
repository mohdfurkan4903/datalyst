"""Whether a column's name says that it points to a column of another table."""

from typing import NamedTuple

from datalyst.core.models import Column, Table
from datalyst.enrichment.column_names import KEY_SUFFIXES, name_tokens

GENERIC_IDS = frozenset({"id", "_id"})
GENERIC_TABLE_TOKENS = frozenset(
    {
        "mstr",
        "master",
        "ref",
        "refs",
        "lkp",
        "lookup",
        "dim",
        "fact",
        "tbl",
        "table",
        "hdr",
        "header",
        "dtl",
        "detail",
        "data",
        "info",
        "list",
        "map",
        "xref",
        "main",
    }
)
ROLE_TOKENS = frozenset(
    {
        "from",
        "to",
        "src",
        "source",
        "dst",
        "dest",
        "target",
        "parent",
        "child",
        "mgr",
        "manager",
        "prev",
        "next",
        "orig",
        "original",
        "primary",
        "secondary",
        "asgn",
        "assigned",
        "assignee",
        "owner",
        "appr",
        "approved",
        "approver",
        "created",
        "updated",
        "modified",
        "by",
        "home",
        "billing",
        "shipping",
        "old",
        "new",
        "reporting",
        "reports",
    }
)
PERSON_TABLE_TOKENS = frozenset(
    {"user", "usr", "emp", "employee", "staff", "person", "member", "agent"}
)


class NameMatch(NamedTuple):
    score: float
    reason: str


SAME_NAME = NameMatch(1.0, "same name")
TABLE_AND_ID = NameMatch(0.9, "table name + id")
TOKENS_MATCH = NameMatch(0.8, "name tokens match")
ABBREVIATED_TABLE_AND_ID = NameMatch(0.6, "abbreviated table name + id")
ABBREVIATION = NameMatch(0.6, "abbreviation")
ACTOR = NameMatch(0.6, "actor column")
NO_OVERLAP = NameMatch(0.0, "no name overlap")
GENERIC_ID = NameMatch(0.0, "generic id")
SAME_COLUMN = NameMatch(0.0, "same column")


def name_score(
    child_table: Table, child: Column, parent_table: Table, parent: Column
) -> NameMatch:
    if child_table.ref == parent_table.ref and child.name == parent.name:
        return SAME_COLUMN
    if child.name.lower() in GENERIC_IDS:
        return GENERIC_ID
    if child.name == parent.name:
        return SAME_NAME

    child_stems = _stems(_own_name(child.name))
    child_topic = child_stems - KEY_SUFFIXES - ROLE_TOKENS
    parent_topic = _stems(parent.name) - KEY_SUFFIXES
    table_topic = _stems(parent_table.name) - GENERIC_TABLE_TOKENS
    if not child_topic:
        is_actor = "by" in child_stems and table_topic & PERSON_TABLE_TOKENS
        return ACTOR if is_actor else NO_OVERLAP
    if not parent_topic:
        return _match_with_table(child_topic, table_topic)
    if child_topic <= parent_topic:
        return TOKENS_MATCH
    if _any_abbreviation(child_topic, parent_topic):
        return ABBREVIATION
    return NO_OVERLAP


def _match_with_table(child_topic: set[str], table_topic: set[str]) -> NameMatch:
    """For a parent that is only called ``id``, so its table has to tell."""
    if child_topic == table_topic:
        return TABLE_AND_ID
    is_as_long = len(child_topic) == len(table_topic)
    if is_as_long and _any_abbreviation(child_topic, table_topic):
        return ABBREVIATED_TABLE_AND_ID
    return NO_OVERLAP


def _own_name(name: str) -> str:
    """The telling part of a field inside an object: ``product_id`` for
    ``items.product_id``, but ``customer._id`` as a whole."""
    parts = name.split(".")
    if parts[-1].lower() in GENERIC_IDS | {"ref", "key"}:
        return ".".join(parts[-2:])
    return parts[-1]


def _stems(name: str) -> set[str]:
    return {_stem(token) for token in name_tokens(name)}


def _stem(token: str) -> str:
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def _any_abbreviation(words: set[str], other_words: set[str]) -> bool:
    return any(
        _abbreviates(word, other) or _abbreviates(other, word)
        for word in words
        for other in other_words
    )


def _abbreviates(short: str, long: str) -> bool:
    return len(short) >= 3 and short != long and long.startswith(short)
