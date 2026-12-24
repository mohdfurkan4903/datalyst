import re

MAX_FACT_LENGTH = 1000

TOO_LONG = f"Not saved for later chats: it is longer than {MAX_FACT_LENGTH} characters."
LOOKS_SECRET = "Not saved for later chats: it looks like it holds a password or key."

# Secrets, but not columns named after them ("token_count").
_SECRET = r"(?:password|passwd|secret|api[ _-]?key|access[ _-]?key|private[ _-]?key)"
_SECRETS = re.compile(
    rf"(?<!\w){_SECRET}s?(?!\w)|"
    rf"(?:{_SECRET}|token)s?\s*(?:=|:|\bis\b)|"
    r"\btokens?\s+(?=\S*\d)\S{8,}|\bbearer\b|\bcredit card\b|"
    r"\b(?:sk-|gsk_|ghp_|github_pat_|AKIA|xox[abp]-)\w{6,}|\b\d{13,19}\b",
    re.IGNORECASE,
)


def looks_secret(text: str) -> bool:
    return bool(_SECRETS.search(text))


def why_not_kept(fact: str) -> str | None:
    if len(fact) > MAX_FACT_LENGTH:
        return TOO_LONG
    return LOOKS_SECRET if looks_secret(fact) else None
