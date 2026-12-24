"""What kind of values a column has, going by its type, its name and its values."""

from collections.abc import Sequence
from dataclasses import dataclass

from datalyst.core.models import SemanticType
from datalyst.core.type_families import TypeFamily
from datalyst.enrichment.column_names import KEY_SUFFIXES
from datalyst.enrichment.text_formats import (
    NUMBER_LIKE_PATTERNS,
    UNMISTAKABLE_PATTERNS,
    date_format_label,
    matching_type,
)

CATEGORY_MAX_DISTINCT = 50
CATEGORY_MAX_RATIO = 0.2
NUMBER_CATEGORY_MAX_DISTINCT = 10
SMALL_TABLE_MAX_ROWS = 20
LOOKUP_MAX_ROWS = 50
FREE_TEXT_MIN_LENGTH = 60

BOOLEAN_PAIRS = [
    {"y", "n"},
    {"yes", "no"},
    {"t", "f"},
    {"true", "false"},
    {"0", "1"},
    {"on", "off"},
    {"active", "inactive"},
]
COUNTRY_WORDS = frozenset({"ctry", "country", "cntry", "nation"})
CURRENCY_WORDS = frozenset({"ccy", "currency", "cur", "curr"})
# The first that fits counts: "amt_cents" is in cents.
NUMBER_WORDS: list[tuple[SemanticType, frozenset[str]]] = [
    (SemanticType.MONEY_CENTS, frozenset({"cents", "cent", "paise", "pence"})),
    (SemanticType.PERCENT, frozenset({"pct", "percent", "percentage"})),
    (
        SemanticType.MONEY,
        frozenset(
            {
                "amt",
                "amount",
                "prc",
                "price",
                "cost",
                "sal",
                "salary",
                "revenue",
                "bdgt",
                "budget",
                "fee",
                "rfnd",
                "refund",
                "total",
                "tot",
                "paid",
                "balance",
                "spend",
                "spent",
            }
        ),
    ),
    (
        SemanticType.QUANTITY,
        frozenset({"qty", "quantity", "cnt", "count", "units", "pts", "points"}),
    ),
]


@dataclass(frozen=True)
class ColumnFacts:
    name_tokens: frozenset[str]
    family: TypeFamily
    texts: Sequence[str]
    distinct_count: float | None
    unique: bool
    row_count: int | None


@dataclass(frozen=True)
class Meaning:
    semantic_type: SemanticType | None
    format: str | None = None


def find_meaning(facts: ColumnFacts) -> Meaning:
    if facts.family == "json":
        return Meaning(SemanticType.JSON)
    if facts.family == "uuid":
        return Meaning(SemanticType.UUID)
    if facts.family == "text" and facts.texts:
        return _meaning_of_text(facts)
    if facts.family in ("integer", "decimal"):
        return Meaning(_type_of_number(facts))
    return Meaning(None)


def _meaning_of_text(facts: ColumnFacts) -> Meaning:
    if semantic_type := matching_type(facts.texts, UNMISTAKABLE_PATTERNS):
        return Meaning(semantic_type)
    if date_format := date_format_label(facts.texts):
        return Meaning(SemanticType.DATE_TEXT, date_format)
    return Meaning(
        matching_type(facts.texts, NUMBER_LIKE_PATTERNS)
        or _type_of_code(facts)
        or _type_of_words(facts)
    )


def _type_of_code(facts: ColumnFacts) -> SemanticType | None:
    if {text.strip().lower() for text in facts.texts} in BOOLEAN_PAIRS:
        return SemanticType.BOOLEAN_FLAG
    if facts.name_tokens & COUNTRY_WORDS and _all_have_letters(facts.texts, 2):
        return SemanticType.COUNTRY_CODE
    if facts.name_tokens & CURRENCY_WORDS and _all_have_letters(facts.texts, 3):
        return SemanticType.CURRENCY_CODE
    return None


def _all_have_letters(texts: Sequence[str], length: int) -> bool:
    return all(len(text) == length and text.isalpha() for text in texts)


def _type_of_words(facts: ColumnFacts) -> SemanticType | None:
    average_length = sum(map(len, facts.texts)) / len(facts.texts)
    if average_length >= FREE_TEXT_MIN_LENGTH:
        return SemanticType.FREE_TEXT
    if facts.unique:
        return _type_of_unique_words(facts)
    if _is_category(facts):
        return SemanticType.CATEGORY
    return None


def _type_of_unique_words(facts: ColumnFacts) -> SemanticType | None:
    if facts.name_tokens & KEY_SUFFIXES:
        return SemanticType.IDENTIFIER
    if facts.row_count is not None and 0 < facts.row_count <= LOOKUP_MAX_ROWS:
        # A small lookup table: its unique names ("Mobile app", "Books")
        # are the labels people ask about, not identifiers.
        return SemanticType.CATEGORY
    return None


def _is_category(facts: ColumnFacts) -> bool:
    if facts.distinct_count is None or facts.distinct_count > CATEGORY_MAX_DISTINCT:
        return False
    if not facts.row_count or facts.row_count <= SMALL_TABLE_MAX_ROWS:
        return True
    return facts.distinct_count / facts.row_count <= CATEGORY_MAX_RATIO


def _type_of_number(facts: ColumnFacts) -> SemanticType | None:
    for semantic_type, words in NUMBER_WORDS:
        if facts.name_tokens & words:
            return semantic_type
    if facts.family != "integer":
        return None
    if facts.unique or facts.name_tokens & KEY_SUFFIXES:
        return SemanticType.IDENTIFIER
    if _is_category_number(facts):
        return SemanticType.CATEGORY
    return None


def _is_category_number(facts: ColumnFacts) -> bool:
    if facts.distinct_count is None or facts.row_count is None:
        return False
    return (
        facts.distinct_count <= NUMBER_CATEGORY_MAX_DISTINCT
        and facts.row_count > SMALL_TABLE_MAX_ROWS
    )
