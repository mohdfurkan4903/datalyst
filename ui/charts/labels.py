import html

LONGEST_NAME = 30


def as_words(name: str) -> str:
    """A column name as people write it: total_revenue is "Total revenue"."""
    words = " ".join(name.replace("_", " ").split())
    return words[:1].upper() + words[1:]


def without_tags(text: str) -> str:
    """Plotly draws tags such as <b> in a name; show them as they are."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def short_name(name: str | None) -> str:
    text = html.unescape(name or "")
    if len(text) > LONGEST_NAME:
        text = f"{text[: LONGEST_NAME - 1].rstrip()}…"
    return without_tags(text)
