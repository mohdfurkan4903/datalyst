"""Which files of a bucket belong to the same table, and what it is called."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

from datalyst.connectors.files.importer import MAX_NAME_LENGTH, table_name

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
    name: str  # of the file, or of the sheet in a workbook
    sheet: bool
    columns: tuple[str, ...]
    fixed: bool = False  # a person chose the name


@dataclass(frozen=True)
class Group:
    id: str  # stays the same while files come and go
    name: str
    parts: tuple[Part, ...]
    partitions: tuple[str, ...]


def partitions(key: str) -> dict[str, str]:
    found = (_PARTITION.fullmatch(f) for f in PurePosixPath(key).parts[:-1])
    return {m[1].lower(): m[2] for m in found if m}


def group(
    parts: Sequence[Part], bucket: str, before: Mapping[str, str] | None = None
) -> list[Group]:
    """Files of a series, such as one per month, become one table if they have the
    same columns. All others have a table of their own. ``before`` has the names given earlier, by group:
    they stay, whatever is added next to them."""
    series: dict[tuple, list[Part]] = {}
    for part in sorted(parts, key=lambda p: (p.key, p.name)):
        columns = tuple(sorted(c.lower() for c in part.columns))
        kinds = tuple(sorted(partitions(part.key)))
        name = part.path if part.fixed else _series(part)
        at = (_folder(part.key), name, part.name if part.sheet else "", columns, kinds)
        series.setdefault(at, []).append(part)
    # Several sets of columns under one name: each file keeps its own name then.
    shapes: dict[tuple, int] = {}
    for at in series:
        shapes[at[:3]] = shapes.get(at[:3], 0) + 1
    ids = {at: repr(at if shapes[at[:3]] > 1 else at[:3]) for at in series}
    given = {i: name for i, name in (before or {}).items() if i in ids.values()}
    groups, taken = [], set(given.values())
    for at, members in series.items():
        name = given.get(ids[at])
        if name is None:
            name = _free(_names(members, bucket, shapes[at[:3]] > 1), taken)
            taken.add(name)
        groups.append(Group(ids[at], name, tuple(members), at[4]))
    return groups


def _folder(key: str) -> str:
    folders = PurePosixPath(key).parts[:-1]
    return "/".join(
        f
        for f in folders
        # orders/2026/01/ and orders/2026/02/ are the same place.
        if not _PARTITION.fullmatch(f) and _VARIES.sub("", f).strip("-_. ")
    )


def _series(part: Part) -> str:
    """The name without what differs from file to file."""
    stem = _stem(part.key)
    plain = re.sub(r"[-_. ()]+", "_", _VARIES.sub("", stem)).strip("_").lower()
    if _GENERIC.fullmatch(plain):
        return ""
    return plain if len(plain) > 1 else stem.lower()


def _stem(key: str) -> str:
    name = PurePosixPath(key).name
    return re.sub(r"(\.[a-z]+)?\.[a-z0-9]+$", "", name, count=1, flags=re.IGNORECASE)


def _names(parts: list[Part], bucket: str, by_file: bool) -> list[str]:
    """Names to try, the best first."""
    first = parts[0]
    if first.fixed:
        return [first.name]
    folder = PurePosixPath(_folder(first.key)).name or bucket
    own = _series(first) or folder
    if by_file:
        own = _stem(first.key)
    if first.sheet:
        return [first.name, f"{own} {first.name}", f"{folder} {own} {first.name}"]
    return [own, f"{folder} {own}", f"{folder} {_stem(first.key)}"]


def _free(names: list[str], taken: set[str]) -> str:
    # The suffix keeps a dot in a name from looking like one.
    found = [table_name(f"{name}.csv") for name in names]
    for name in found:
        if name not in taken:
            return name
    count = 2
    while (name := f"{found[-1][: MAX_NAME_LENGTH - 5]}_{count}") in taken:
        count += 1
    return name
