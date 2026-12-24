import re

from datalyst.pdf.currency import ANY_SIGN

AMOUNT = re.compile(
    rf"[-+(−–\s]*(?:{ANY_SIGN}|[A-Z]{{3}}|Rs\.?)?[-(\s]*(?:\d[\d.,'’\s]*|\.\d+)\s*%?\s*"
    rf"(?:{ANY_SIGN}|[A-Z]{{3}})?[\s)%-]*"
)
YEAR = re.compile(r"(FY\s?)?(19|20)\d{2}([-/]\d{2,4})?")
DIGIT = re.compile(r"\d")
ROMAN_NUMERAL = re.compile(r"[ivxlc]+", re.IGNORECASE)

# "(₹ in lakhs)", "Amounts in thousands of US dollars", "$ millions", "USD '000"
AMOUNT_UNIT = re.compile(
    r"\b(thousands?|millions?|billions?|lakhs?|lacs?|crores?|mn|bn|tsd|mio)\b|'000|’000",
    re.IGNORECASE,
)
# "Rent ........ 1,200"
DOT_LEADER = re.compile(r"(\s*\.){3,}\s*$")
# "1.", "2.3", "(a)", "iv)", "[7]", "•"
LIST_MARKER = re.compile(
    r"[•●○◦▪■‣·*\-–−—\uf0b7\uf0a7]|[(\[]?(\d{1,3}(\.\d{1,3})*|[a-z]|[ivxlc]+)[.)\]]*",
    re.IGNORECASE,
)
SECTION_NUMBER = re.compile(
    r"\s*(\d+(\.\d+)*\.?|[A-Z]\.|chapter|part|appendix)\s", re.IGNORECASE
)
CONTENTS_HEADING = re.compile(
    r"\b(contents|index|inhalt|sommaire|índice)\b", re.IGNORECASE
)
# What pdfplumber gives for a letter whose font doesn't say which one it is.
UNKNOWN_LETTER = re.compile(r"\(cid:\d+\)|�")


def looks_like_amount(text: str) -> bool:
    """Loose, to tell numbers from texts. ``is_amount`` in drafts/amounts.py is strict."""
    return bool(AMOUNT.fullmatch(text))


def has_amount_after_label(row: list[str]) -> bool:
    return any(
        looks_like_amount(value) and not YEAR.fullmatch(value) for value in row[1:]
    )
