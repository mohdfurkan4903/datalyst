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
# As the facts say it.
_COMPARED = re.compile(r": from \S+ to ([-\d.,]*\d)")
_SO_FAR = re.compile(r"(?P<period>.+?) isn't over yet, .*\((?P<amount>\S+) so far\)")
# As a text says it: "fell from 114 in November to just 101".
_CHANGE = re.compile(
    r"\bfrom\b.{0,80}?\bto\s+(?:(?:just|only|about|around)\s+)?[$€£₹¥]?"
    r"(\d[\d,]*(?:\.\d+)?%?)",
    re.IGNORECASE,
)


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
    if period := _compares_too_early(text, sources.texts):
        return f"{period} isn't over yet: don't compare its number with others."
    # Not the query: "$" is part of some query languages.
    if currency := _unknown_currency(text, " ".join(sources.texts)):
        return f"Nothing says that the amounts are in {currency}."
    return None


def _compares_too_early(text: str, given: list[str]) -> str | None:
    """A period that isn't over yet, when the text says that a number went from
    another one to its number so far."""
    ends = [found[1] for fact in given for found in _COMPARED.finditer(fact)]
    for fact in given:
        if not (running := _SO_FAR.match(fact)):
            continue
        for change in _CHANGE.finditer(text):
            is_so_far = not numbers_not_in(change[1], [running["amount"]], 0)
            if is_so_far and numbers_not_in(change[1], ends, 0):
                return running["period"]
    return None


def _unknown_currency(text: str, given: str) -> str | None:
    for name, pattern in _CURRENCIES.items():
        mentioned = re.search(pattern, text, re.IGNORECASE)
        if mentioned and not re.search(pattern, given, re.IGNORECASE):
            return name
    return None
