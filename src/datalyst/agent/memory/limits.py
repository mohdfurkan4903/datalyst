import re

MAX_FACT_LENGTH = 1000

TOO_LONG = f"Not saved for later chats: it is longer than {MAX_FACT_LENGTH} characters."
LOOKS_SECRET = "Not saved for later chats: it looks like it holds a password or key."

# Secrets, but not columns named after them ("token_count").
_SECRET = (
    r"(?:password|passwd|pwd|secret|api[ _-]?key|access[ _-]?key|private[ _-]?key)"
)
_SECRETS = re.compile(
    rf"(?<!\w){_SECRET}s?(?!\w)|"
    rf"(?:{_SECRET}|token)s?\s*(?:=|:|\bis\b)|"
    r"\btokens?\s+(?=\S*\d)\S{8,}|\bbearer\b|\bcredit card\b|"
    r"\b(?:sk-|gsk_|ghp_|github_pat_|AKIA|xox[abp]-)\w{6,}|\b\d{13,19}\b",
    re.IGNORECASE,
)


# In groups, as on the card: 4111 1111 1111 1111, or 3782 822463 10005.
_GROUPED_NUMBER = re.compile(
    r"(?<!\d)(?:\d{4}(?:[ -]\d{4}){2}[ -]\d{1,7}|\d{4}[ -]\d{6}[ -]\d{4,5})(?!\d)"
)


def looks_secret(text: str) -> bool:
    if _SECRETS.search(text):
        return True
    return any(_is_card_number(found) for found in _GROUPED_NUMBER.findall(text))


def _is_card_number(text: str) -> bool:
    """By its check digit, which a list of years doesn't have."""
    digits = [int(character) for character in reversed(text) if character.isdigit()]
    doubled = [sum(divmod(2 * digit, 10)) for digit in digits[1::2]]
    return (sum(digits[::2]) + sum(doubled)) % 10 == 0


def why_not_kept(fact: str) -> str | None:
    if len(fact) > MAX_FACT_LENGTH:
        return TOO_LONG
    return LOOKS_SECRET if looks_secret(fact) else None
