"""Remembers which file each table came from, in a hidden file next to the tables. So a
newer version of a file replaces its own tables, and never those of another file."""

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Self

ORIGINS_FILE = ".origins.json"


@dataclass(frozen=True)
class Origin:
    file: str  # without its ending: sales.xlsx is a newer version of sales.csv
    table: str  # what the table is called in the file

    @classmethod
    def of(cls, filename: str, table: str) -> Self:
        return cls(Path(filename).stem.casefold(), table)


def read_origins(directory: Path) -> dict[str, Origin]:
    """By the name of the table. One that was added before this was remembered is not
    in it."""
    try:
        saved = json.loads((directory / ORIGINS_FILE).read_text("utf-8"))
        return {table: Origin(**origin) for table, origin in saved.items()}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def write_origins(directory: Path, origins: dict[str, Origin]) -> None:
    pending = directory / f"{ORIGINS_FILE}.tmp"
    saved = {table: asdict(origin) for table, origin in origins.items()}
    pending.write_text(json.dumps(saved), "utf-8")
    os.replace(pending, directory / ORIGINS_FILE)
