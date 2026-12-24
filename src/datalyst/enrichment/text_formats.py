"""What texts are, going by how they are written."""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime

from datalyst.core.models import SemanticType

MATCH_RATIO = 0.9

TypePatterns = Sequence[tuple[SemanticType, re.Pattern[str]]]

UNMISTAKABLE_PATTERNS: TypePatterns = (
    (SemanticType.EMAIL, re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")),
    (SemanticType.URL, re.compile(r"^https?://\S+$", re.IGNORECASE)),
    (
        SemanticType.UUID,
        re.compile(
            r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
            re.IGNORECASE,
        ),
    ),
    (SemanticType.IP_ADDRESS, re.compile(r"^(\d{1,3}\.){3}\d{1,3}$")),
)
# Dates look like these too, so look for dates first.
NUMBER_LIKE_PATTERNS: TypePatterns = (
    (SemanticType.NUMERIC_TEXT, re.compile(r"^[-+]?\d+([.,]\d+)?$")),
    (SemanticType.PHONE, re.compile(r"^\+?[\d\s().-]{7,20}$")),
)


@dataclass(frozen=True)
class DateFormat:
    label: str
    pattern: re.Pattern[str]
    parse_format: str

    def fits(self, text: str) -> bool:
        if not self.pattern.match(text):
            return False
        try:
            datetime.strptime(text, self.parse_format)
        except ValueError:
            return False
        return True


DAY_FIRST = DateFormat("DD/MM/YYYY", re.compile(r"^\d{2}/\d{2}/\d{4}$"), "%d/%m/%Y")
DATE_FORMATS = (
    DateFormat("YYYYMMDD", re.compile(r"^\d{8}$"), "%Y%m%d"),
    DateFormat("YYYY-MM-DD", re.compile(r"^\d{4}-\d{2}-\d{2}$"), "%Y-%m-%d"),
    DateFormat("YYYY/MM/DD", re.compile(r"^\d{4}/\d{2}/\d{2}$"), "%Y/%m/%d"),
    DAY_FIRST,
    DateFormat("DD-MM-YYYY", re.compile(r"^\d{2}-\d{2}-\d{4}$"), "%d-%m-%Y"),
)
ISO_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}")


def matching_type(texts: Sequence[str], patterns: TypePatterns) -> SemanticType | None:
    for semantic_type, pattern in patterns:
        if _most(texts, pattern.match):
            return semantic_type
    return None


def date_format_label(texts: Sequence[str]) -> str | None:
    for date_format in DATE_FORMATS:
        if _most(texts, date_format.fits):
            if date_format is DAY_FIRST and not _some_day_is_above_12(texts):
                return "DD/MM/YYYY or MM/DD/YYYY"
            return date_format.label
    if _most(texts, ISO_TIMESTAMP.match):
        return "ISO 8601 timestamp"
    return None


def _some_day_is_above_12(texts: Sequence[str]) -> bool:
    return any(int(text[:2]) > 12 for text in texts)


def _most(texts: Sequence[str], fits: Callable[[str], object]) -> bool:
    if not texts:
        return False
    fitting = sum(1 for text in texts if fits(text))
    return fitting / len(texts) >= MATCH_RATIO
