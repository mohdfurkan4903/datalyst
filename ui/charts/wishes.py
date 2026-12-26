"""What a question says about how its answer should look, such as "as a pie chart"."""

import re

TABLE = "table"
ANY_CHART = "chart"

_CHART = r"(?:chart|graph|plot|diagram)s?"
_SHOWN_AS = r"(?:as|in|into|to|with)\s+(?:an?\s+|the\s+)?(?:\w+\s+)?"
# The first that fits counts, so "no pie chart" is not a wish for one.
_WISHES = (
    (
        TABLE,
        rf"\b(?:no|without|not|don'?t|skip|remove|hide)\b[^.,;?!]{{0,25}}?\b{_CHART}\b",
    ),
    ("pie", rf"\b(?:pie|donut|doughnut)\s*{_CHART}\b|\bas\s+an?\s+(?:pie|donut)\b"),
    ("bar", rf"\b(?:bar|column)\s*{_CHART}\b|\bas\s+(?:an?\s+)?(?:bars?|columns)\b"),
    ("line", rf"\bline\s*{_CHART}\b|\bas\s+(?:an?\s+)?lines?\b"),
    (TABLE, r"\b(?:as|in)\s+an?\s+table\b|\b(?:only|just)\s+(?:the|an?)\s+table\b"),
    (ANY_CHART, rf"\b{_SHOWN_AS}{_CHART}\b"),
    (
        ANY_CHART,
        rf"\b(?:show|draw|make|create|give)\s+(?:me\s+)?(?:an?|the)\s+{_CHART}\b",
    ),
    (ANY_CHART, r"^\W*(?:please\s+)?(?:plot|graph|chart|visuali[sz]e|draw)\b"),
)


def wished_view(question: str) -> str | None:
    """One of "table", "line", "bar" and "pie", or "chart" for any. None without a wish."""
    text = question.replace("’", "'")
    for view, words in _WISHES:
        if re.search(words, text, re.IGNORECASE):
            return view
    return None
