"""Numbers in English words."""

UNITS = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
TENS = [
    "zero",
    "ten",
    "twenty",
    "thirty",
    "forty",
    "fifty",
    "sixty",
    "seventy",
    "eighty",
    "ninety",
]
SCALES = ("", " thousand", " million", " billion", " trillion")
MOST_DIGITS = 3 * len(SCALES)

IRREGULAR_ORDINALS = {
    "one": "first",
    "two": "second",
    "three": "third",
    "five": "fifth",
    "eight": "eighth",
    "nine": "ninth",
    "twelve": "twelfth",
}


def whole_in_words(number: int) -> str:
    """0 to 999 trillion: 1225 is one thousand two hundred twenty-five."""
    if number == 0:
        return UNITS[0]
    groups = []
    for scale in SCALES:
        number, group = divmod(number, 1000)
        if group:
            groups.append(_below_thousand(group) + scale)
    return " ".join(reversed(groups))


def decimal_in_words(whole: str, decimals: str) -> str:
    """ "3" and "10" is three point one: zeros at the end say nothing."""
    words = whole_in_words(int(whole))
    decimals = decimals.rstrip("0")
    if not decimals:
        return words
    return f"{words} point {' '.join(UNITS[int(digit)] for digit in decimals)}"


def year_in_words(year: int) -> str:
    """1900 to 2099, the way people say it."""
    century, rest = divmod(year, 100)
    if 2000 <= year <= 2009:
        return whole_in_words(year)
    if rest == 0:
        return f"{whole_in_words(century)} hundred"
    if rest < 10:
        return f"{whole_in_words(century)} oh {UNITS[rest]}"
    return f"{whole_in_words(century)} {whole_in_words(rest)}"


def ordinal_in_words(number: int) -> str:
    """1 to 99: first, twentieth, thirty-first."""
    words = whole_in_words(number)
    start, dash, last = words.rpartition("-")
    if last.endswith("y"):
        return f"{last[:-1]}ieth"
    return f"{start}{dash}{IRREGULAR_ORDINALS.get(last, f'{last}th')}"


def _below_thousand(number: int) -> str:
    hundreds, rest = divmod(number, 100)
    words = [f"{UNITS[hundreds]} hundred"] if hundreds else []
    if rest:
        words.append(_below_hundred(rest))
    return " ".join(words)


def _below_hundred(number: int) -> str:
    if number < 20:
        return UNITS[number]
    tens, units = divmod(number, 10)
    return TENS[tens] + (f"-{UNITS[units]}" if units else "")
