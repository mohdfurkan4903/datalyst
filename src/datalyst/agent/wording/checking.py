"""Whether a text may be shown: what it says has to be in the data."""

import re
from dataclasses import dataclass

from datalyst.agent.wording.numbers import numbers_not_in

LONGEST_TEXT = 700
_CURRENCIES = {
    "dollars": r"\$|\bdollars?\b|\busd\b",
    "euros": r"€|\beuros?\b|\beur\b",
    "pounds": r"£|\bpounds?\b|\bgbp\b",
    "rupees": r"₹|\brupees?\b|\binr\b|\brs\b",
    "yen": r"¥|\byen\b|\bjpy\b",
}


@dataclass(frozen=True)
class Sources:
    """Where the words and numbers of a text may come from."""

    texts: list[str]  # what the model was given
    query: str
    row_count: int


def problem_with(text: str, sources: Sources) -> str | None:
    if not text:
        return "It is empty."
    if len(text) > LONGEST_TEXT:
        return "It is too long."
    known = [*sources.texts, sources.query]
    if unknown := numbers_not_in(text, known, sources.row_count):
        listed = ", ".join(unknown[:5])
        return f"These numbers are not in the rows or facts: {listed}."
    # Not the query: "$" is part of some query languages.
    if currency := _unknown_currency(text, " ".join(sources.texts)):
        return f"Nothing says that the amounts are in {currency}."
    return None


def _unknown_currency(text: str, given: str) -> str | None:
    for name, pattern in _CURRENCIES.items():
        mentioned = re.search(pattern, text, re.IGNORECASE)
        if mentioned and not re.search(pattern, given, re.IGNORECASE):
            return name
    return None
