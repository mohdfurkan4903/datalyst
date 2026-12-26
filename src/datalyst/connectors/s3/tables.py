"""Which files of a bucket belong to the same table, and what it is called."""

import hashlib
import json
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import NamedTuple

from datalyst.connectors.files.names import MAX_NAME_LENGTH, table_name
from datalyst.connectors.files.writing import NOTHING_TOLD, ToldWriting, Writing

# A folder such as "year=2026" says something about every row of the files in it.
_PARTITION = re.compile(r"([A-Za-z_][\w-]*)=(.*)")
# Dates, counters and generated ids: what differs between the files of a series.
_VARIES = re.compile(
    r"[0-9a-f]{8}-[0-9a-f-]{27}|(?<![a-z0-9])(?=[0-9a-f]*\d)[0-9a-f]{12,}(?![a-z0-9])"
    r"|(?<![a-z])[tv]?\d+[tz]?(?![a-z])"
    r"|(?<![a-z])(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec|january"
    r"|february|march|april|june|july|august|september|october|november|december)"
    r"(?![a-z])",
    re.IGNORECASE,
)
# Names that programs give. The folder says more.
_GENERIC = re.compile(
    r"(part|data|file|export|run|output|snappy|chunk|c|_|-|\W)*", re.IGNORECASE
)


@dataclass(frozen=True)
class Part:
    """One table of one file, as Parquet on this server."""

    key: str
    version: str
    path: str  # below the folder with the parts
    name: str  # of the file, or in a workbook of the sheet or the number of the table
    sheet: bool
    columns: tuple[str, ...]
    fixed: bool = False  # a person chose the name
    writing: Writing | None = None  # of a CSV file
    told: ToldWriting = field(default_factory=NOTHING_TOLD.copy)


@dataclass(frozen=True)
class Group:
    """The parts of one table."""

    id: str  # stays the same while files come and go
    name: str
    parts: tuple[Part, ...]
    partitions: tuple[str, ...]

    @property
    def digest(self) -> str:
        """Changes when the table has other files, or another version of one."""
        parts = json.dumps([[part.key, part.path] for part in self.parts])
        return hashlib.sha256(parts.encode()).hexdigest()


class SeriesKey(NamedTuple):
    """What the parts of one table have in common."""

    folder: str
    file_name: str  # without what differs from file to file
    sheet_name: str
    columns: tuple[str, ...]
    partitions: tuple[str, ...]

    @property
    def place(self) -> tuple[str, str, str]:
        return self.folder, self.file_name, self.sheet_name


def partitions(key: str) -> dict[str, str]:
    """What the folders of a file say about its rows."""
    folders = PurePosixPath(key).parts[:-1]
    matches = [_PARTITION.fullmatch(folder) for folder in folders]
    return {match[1].lower(): match[2] for match in matches if match}


def group(
    parts: Sequence[Part], bucket: str, names_before: Mapping[str, str] | None = None
) -> list[Group]:
    """Files of a series, such as one per month, become one table if they have the
    same columns. All others have a table of their own. ``names_before`` has the names
    given earlier, by group: they stay, whatever is added next to them."""
    series: dict[SeriesKey, list[Part]] = {}
    for part in sorted(parts, key=lambda part: (part.key, part.name)):
        series.setdefault(_series_key(part), []).append(part)
    # Several sets of columns in one place: each file keeps its own name then.
    keys_in_place = Counter(key.place for key in series)
    ids = {key: _group_id(key, keys_in_place[key.place] == 1) for key in series}
    current_ids = set(ids.values())
    names = {
        group_id: name
        for group_id, name in (names_before or {}).items()
        if group_id in current_ids
    }
    groups = []
    for key, members in series.items():
        group_id = ids[key]
        if group_id not in names:
            by_file = keys_in_place[key.place] > 1
            names[group_id] = _free_name(
                _possible_names(members[0], bucket, by_file), set(names.values())
            )
        groups.append(Group(group_id, names[group_id], tuple(members), key.partitions))
    return groups


def _series_key(part: Part) -> SeriesKey:
    return SeriesKey(
        folder=_steady_folder(part.key),
        file_name=part.path if part.fixed else _series_name(part.key),
        sheet_name=part.name if part.sheet else "",
        columns=tuple(sorted(column.lower() for column in part.columns)),
        partitions=tuple(sorted(partitions(part.key))),
    )


def _group_id(key: SeriesKey, is_alone_in_place: bool) -> str:
    # WARNING: kept with the source. Another text would give its tables new names.
    return repr(key.place if is_alone_in_place else tuple(key))


def _steady_folder(key: str) -> str:
    """The folder without the parts that differ between the files of a series:
    orders/2026/01/ and orders/2026/02/ are the same place."""
    folders = PurePosixPath(key).parts[:-1]
    return "/".join(
        folder
        for folder in folders
        if not _PARTITION.fullmatch(folder) and _VARIES.sub("", folder).strip("-_. ")
    )


def _series_name(key: str) -> str:
    """The file's name without what differs from file to file."""
    stem = _stem(key)
    steady = re.sub(r"[-_. ()]+", "_", _VARIES.sub("", stem)).strip("_").lower()
    if _GENERIC.fullmatch(steady):
        return ""
    return steady if len(steady) > 1 else stem.lower()


def _stem(key: str) -> str:
    """The file's name without its type, also without both of ".csv.gz"."""
    name = PurePosixPath(key).name
    return re.sub(r"(\.[a-z]+)?\.[a-z0-9]+$", "", name, count=1, flags=re.IGNORECASE)


def _possible_names(part: Part, bucket: str, by_file: bool) -> list[str]:
    """Names to try for the table that begins with this part, the best first."""
    if part.fixed:
        return [part.name]
    stem = _stem(part.key)
    folder = PurePosixPath(_steady_folder(part.key)).name or bucket
    own = stem if by_file else _series_name(part.key) or folder
    if part.name.isdecimal():  # another table in the only sheet
        return [f"{own} {part.name}", f"{folder} {own} {part.name}"]
    if part.sheet:
        return [part.name, f"{own} {part.name}", f"{folder} {own} {part.name}"]
    return [own, f"{folder} {own}", f"{folder} {stem}"]


def _free_name(possible_names: Sequence[str], taken: set[str]) -> str:
    # The suffix keeps a dot in a name from looking like one.
    table_names = [table_name(f"{name}.csv") for name in possible_names]
    for name in table_names:
        if name not in taken:
            return name
    beginning = table_names[-1][: MAX_NAME_LENGTH - 5]
    number = 2
    while f"{beginning}_{number}" in taken:
        number += 1
    return f"{beginning}_{number}"
