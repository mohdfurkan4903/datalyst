"""Writes a text the way it is said: "$5.20, up 3%" is "five dollars and twenty cents,
up three percent". A voice guesses at figures and symbols, and sometimes wrongly."""

import re
from datetime import date

from datalyst.llm.reading_aloud.numbers import (
    MOST_DIGITS,
    decimal_in_words,
    ordinal_in_words,
    whole_in_words,
    year_in_words,
)

# The name of a currency, and of its hundredth.
CURRENCIES = {
    "$": ("dollars", "cents"),
    "€": ("euros", "cents"),
    "£": ("pounds", "pence"),
    "₹": ("rupees", "paise"),
}
CODES = {
    "USD": "US dollars",
    "EUR": "euros",
    "GBP": "British pounds",
    "INR": "Indian rupees",
}
SCALE = "thousand|million|billion|trillion"
SCALE_LETTERS = {"k": "thousand", "K": "thousand", "M": "million", "B": "billion"}
MONTHS = tuple(f"{date(2000, month, 1):%B}" for month in range(1, 13))
MONTH = "|".join(MONTHS)

# Not part of a code, a time or a longer number, such as A-12, 10:30 or 1.2.3.
_ALONE = r"(?<![\w.,:/-])"
_ENDS = r"(?![\w:/]|[.,-]\w)"
_ISO_DAY = re.compile(rf"{_ALONE}(\d{{4}})-(\d\d)-(\d\d){_ENDS}")
_ISO_PERIOD = re.compile(rf"{_ALONE}(\d{{4}})-(?:(\d\d)|Q([1-4])|W(\d\d)){_ENDS}")
_DAY_FIRST = re.compile(rf"{_ALONE}(\d\d?) ({MONTH})\b")
_DAY_LAST = re.compile(rf"\b({MONTH}) (\d\d?){_ENDS}")
_NUMBER = re.compile(
    rf"(?<![\w.,:/])(?<!\w-)(?P<minus>[-−])?(?:(?P<symbol>[$€£₹])\s?)?"
    rf"(?P<whole>\d{{1,3}}(?:,\d{{2,3}})+|\d+)(?:\.(?P<decimals>\d+))?"
    rf"(?: (?P<scale>{SCALE})\b|(?P<letter>[kKMB])\b)?(?P<percent>\s?%)?{_ENDS}"
)
_CODE = re.compile(rf"(?<=[a-z] )({'|'.join(CODES)})\b")
_NOT_SAID = re.compile(r"[*_`#<>|\\]+|[\U0001F000-\U0001FFFF\u2600-\u27BF\uFE0F]")


def as_spoken(text: str) -> str:
    text = _ISO_DAY.sub(_say_iso_day, text)
    text = _ISO_PERIOD.sub(_say_iso_period, text)
    text = _DAY_FIRST.sub(_say_day_first, text)
    text = _DAY_LAST.sub(_say_day_last, text)
    text = _NUMBER.sub(_say_number, text)
    text = _CODE.sub(lambda code: CODES[code[1]], text)
    return " ".join(_NOT_SAID.sub(" ", text.replace("&", " and ")).split())


def _say_iso_day(found: re.Match) -> str:
    try:
        day = date(int(found[1]), int(found[2]), int(found[3]))
    except ValueError:
        return found[0]
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def _say_iso_period(found: re.Match) -> str:
    year, month, quarter, week = found.groups()
    if quarter:
        return f"the {ordinal_in_words(int(quarter))} quarter of {year}"
    if week:
        return f"week {int(week)} of {year}"
    is_month = 1 <= int(month) <= 12
    return f"{MONTHS[int(month) - 1]} {year}" if is_month else found[0]


def _say_day_first(found: re.Match) -> str:
    day = int(found[1])
    if not 1 <= day <= 31:
        return found[0]
    return f"the {ordinal_in_words(day)} of {found[2]}"


def _say_day_last(found: re.Match) -> str:
    day = int(found[2])
    return f"{found[1]} {ordinal_in_words(day)}" if 1 <= day <= 31 else found[0]


def _say_number(found: re.Match) -> str:
    whole, decimals = found["whole"].replace(",", ""), found["decimals"] or ""
    if len(whole) > MOST_DIGITS or (len(whole) > 1 and whole.startswith("0")):
        return found[0]  # a code rather than an amount
    minus = "minus " if found["minus"] else ""
    scale = found["scale"] or SCALE_LETTERS.get(found["letter"])
    if symbol := found["symbol"]:
        said = _say_money(whole, decimals, scale, symbol)
    elif _is_year(found):
        said = year_in_words(int(whole))
    else:
        said = decimal_in_words(whole, decimals)
        said += f" {scale}" if scale else ""
    return f"{minus}{said}{' percent' if found['percent'] else ''}"


def _is_year(found: re.Match) -> bool:
    """Amounts of four digits have a comma in answers, and years don't."""
    others = ("minus", "decimals", "scale", "letter", "percent")
    has_more = any(found[other] for other in others)
    return bool(re.fullmatch(r"(19|20)\d\d", found["whole"])) and not has_more


def _say_money(whole: str, decimals: str, scale: str | None, symbol: str) -> str:
    name, hundredth = CURRENCIES[symbol]
    if scale:
        return f"{decimal_in_words(whole, decimals)} {scale} {name}"
    if len(decimals) > 2:
        return f"{decimal_in_words(whole, decimals)} {name}"
    cents = int(decimals.ljust(2, "0")) if decimals else 0
    said = f"{whole_in_words(int(whole))} {_one(int(whole), name)}"
    said_cents = f"{whole_in_words(cents)} {_one(cents, hundredth)}"
    if not cents:
        return said
    return f"{said} and {said_cents}" if int(whole) else said_cents


def _one(count: int, name: str) -> str:
    """ "dollars" is "dollar" for one of them."""
    singular = {"pence": "penny", "paise": "paisa"}.get(name, name.removesuffix("s"))
    return singular if count == 1 else name
