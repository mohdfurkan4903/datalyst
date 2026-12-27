"""Which columns count different people or things. Someone who bought in two months is
in the count of both, so adding the months up counts them twice."""

import re

from datalyst.agent.wording.calls import end_of_call

_COUNTS = re.compile(
    r"\bcount\w*\s*\(\s*distinct\b|\buniq\w*\s*\(|\bapprox\w*distinct\w*\s*\(",
    re.IGNORECASE,
)
# What can follow the count: the end of COALESCE(..., 0), and then its name.
_NAME = re.compile(
    r"(?:\s*(?:,[^(),]*)?\))*\s*(?:as\s+)?"
    r"(?:[\"`\[](?P<quoted>[^\"`\]]+)[\"`\]]|(?P<plain>\w+))",
    re.IGNORECASE,
)
_SIZE_OF_SET = re.compile(r"[\"']?(\w+)[\"']?\s*:\s*\{\s*[\"']?\$size\b")
_UNNAMED = ("count", "uniq", "approx")


def counts_different_things(column: str, query: str) -> bool:
    name = column.lower()
    if "$addToSet" in query and name in {
        found.lower() for found in _SIZE_OF_SET.findall(query)
    }:
        return True
    names = [_name_after(query, count) for count in _COUNTS.finditer(query)]
    if name in names:
        return True
    return None in names and (not name or name.startswith(_UNNAMED))


def _name_after(query: str, count: re.Match) -> str | None:
    """The name the query gives to a count, if it gives one."""
    named = _NAME.match(query, end_of_call(query, query.index("(", count.start())))
    if named is None:
        return None
    name = (named["quoted"] or named["plain"]).lower()
    return None if name == "from" else name
