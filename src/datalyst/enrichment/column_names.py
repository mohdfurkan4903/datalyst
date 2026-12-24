import re

KEY_SUFFIXES = frozenset(
    {"id", "cd", "code", "no", "num", "nbr", "key", "ref", "fk", "sk"}
)


def name_tokens(name: str) -> list[str]:
    """The words in a name: ``order``, ``item`` and ``id`` for ``OrderItemID``."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    return re.findall(r"[a-z0-9]+", spaced.lower())
