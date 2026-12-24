import re
from collections.abc import Collection, Iterable
from pathlib import Path

from datalyst.core.names import letters_of

MAX_NAME_LENGTH = 63


def table_name(text: str) -> str:
    """A safe table name from a file name or sheet name."""
    name = _identifier(Path(text).stem)
    if not name:
        return "table"
    return f"t_{name}" if name[0].isdigit() else name


def column_names(titles: list[str]) -> list[str]:
    """Clean, unique, SQL-friendly column names, in the original order."""
    return unique_names(
        _column_name(str(title), position)
        for position, title in enumerate(titles, start=1)
    )


def unique_names(names: Iterable[str]) -> list[str]:
    """The names, with a number after each that was there before."""
    unique: list[str] = []
    for name in names:
        unique.append(free_name(name, unique))
    return unique


def free_name(name: str, taken: Collection[str]) -> str:
    free, number = name, 1
    while free in taken:
        number += 1
        free = f"{name}_{number}"
    return free


def _column_name(title: str, position: int) -> str:
    name = _identifier(title)
    if not name:
        return f"column_{position}"
    return f"c_{name}" if name[0].isdigit() else name


def _identifier(text: str) -> str:
    """Lower-case letters and digits, joined by "_". Accents are dropped ("Café" is
    cafe); letters of other scripts stay, or every Hindi column would be nameless."""
    name = re.sub(r"_+", "_", letters_of(text, "_")).strip("_")
    # Counted in bytes: it is also the name of a file.
    name = name.encode()[: MAX_NAME_LENGTH * 2].decode(errors="ignore")
    return name[:MAX_NAME_LENGTH].rstrip("_")
