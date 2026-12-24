import re

from datalyst.pdf import currency

_DIGITS = r"\d[\d.,' \u00a0\u202f]*|\.\d+"
_AMOUNT = re.compile(
    rf"(?P<bracket>\()?\s*(?P<sign>[-+−–])?\s*(?P<symbol>{currency.SIGN_OR_CODE})?\s*"
    rf"(?P<bracket_after_symbol>\()?\s*(?P<sign_after_symbol>[-+−–])?\s*"
    rf"(?P<digits>{_DIGITS})\s*(?P<percent>%)?\s*"
    rf"(?P<symbol_at_end>{currency.SIGN_OR_CODE})?\s*(?P<minus_at_end>-)?\s*"
    rf"(?P<closing_bracket>\))?\s*(?P<percent_at_end>%)?"
)
# 12,34,567.00
_INDIAN_GROUPS = re.compile(r"\d{1,2}(,\d{2})+,\d{3}(\.\d+)?")
# 1 234 567,00
_SPACED_GROUPS = re.compile(r"\d{1,3}([ '\u00a0\u202f]\d{3})+([.,]\d+)?")
_PLAIN = re.compile(r"[\d.,]+")

_WORDS_FOR_ZERO = frozenset({"nil"})
_NO_AMOUNT = _WORDS_FOR_ZERO | {"-", "–", "—", "−", "- -", "--", "n/a", "na", "n.a."}


def normalized_amount(text: str) -> str | None:
    """The amount as the file importer reads it: (1,234) is -1,234. None if the text is
    not an amount."""
    match = _AMOUNT.fullmatch(text.strip())
    if match is None:
        return None
    digits = _normalized_digits(match["digits"].strip())
    is_opened = bool(match["bracket"] or match["bracket_after_symbol"])
    is_closed = bool(match["closing_bracket"])
    if digits is None or is_opened != is_closed:
        return None
    signs = {match["sign"], match["sign_after_symbol"], match["minus_at_end"]} - {
        None,
        "+",
    }
    sign = "-" if signs or is_opened else ""
    symbol = match["symbol"] or match["symbol_at_end"] or ""
    symbol = symbol if len(symbol) == 1 else ""
    percent = "%" if match["percent"] or match["percent_at_end"] else ""
    return f"{sign}{symbol}{digits}{percent}"


def _normalized_digits(digits: str) -> str | None:
    if _INDIAN_GROUPS.fullmatch(digits):
        return digits.replace(",", "")
    if _SPACED_GROUPS.fullmatch(digits):
        return re.sub(r"[ '\u00a0\u202f]", "", digits)
    return digits if _PLAIN.fullmatch(digits) else None


def is_amount(text: str) -> bool:
    return normalized_amount(text) is not None


def stands_for_no_amount(text: str) -> bool:
    return text.lower() in _NO_AMOUNT


def stands_for_zero(text: str) -> bool:
    return text.lower() in _WORDS_FOR_ZERO
