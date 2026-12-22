"""Checks a pipeline's field names and values against what a collection holds.

MongoDB doesn't mind a field that doesn't exist, or a date compared with a
text: it answers with nothing, which looks like a real answer. These checks
turn such mistakes into errors, so they get corrected."""

import difflib
import re
from collections.abc import Iterable, Iterator, Mapping
from typing import Any

from datalyst.connectors.mongodb.query import MongoQuery

COMPARISONS = frozenset({"$eq", "$ne", "$gt", "$gte", "$lt", "$lte", "$in", "$nin"})
NUMBER_TYPES = frozenset({"int", "long", "double", "decimal"})
# Stages that turn parts of a document into the document itself.
RESHAPING = ("$replaceRoot", "$replaceWith")

_ISO = re.compile(r"\d{4}-\d{2}(-\d{2}.*)?$")
_HEX_ID = re.compile(r"[0-9a-fA-F]{24}$")

# Each field's path to its type, for the collections a query reads.
Fields = Mapping[str, str]


def query_fields(query: MongoQuery, collections: Mapping[str, Fields]) -> Fields:
    """The fields a query can use: those of each collection it reads, and those
    of joined ones under the name the join gives them."""
    merged: dict[str, str] = {}
    for name in query.collections:
        for path, kind in collections[name].items():
            # Two collections may use one name for different things.
            merged[path] = kind if merged.get(path, kind) == kind else ""
    for joined, name in joined_collections(query).items():
        merged[joined] = "array<object>"
        for path, kind in collections[name].items():
            merged[f"{joined}.{path}"] = kind
    return merged


def joined_collections(query: MongoQuery) -> dict[str, str]:
    """The name each plain join gives its documents, and their collection."""
    return {
        value["as"]: value["from"]
        for name, value in _stages(query.pipeline)
        if _plain_join(name, value)
    }


def _plain_join(name: str, value: Any) -> bool:
    """A $lookup that gives the other collection's documents as they are."""
    return (
        name == "$lookup"
        and "pipeline" not in value
        and isinstance(value.get("as"), str)
        and "." not in value["as"]
        and isinstance(value.get("from"), str)
    )


def wrong_joins(query: MongoQuery, collections: Mapping[str, Fields]) -> list[str]:
    """Joins of an id with a text, which match nothing."""
    made = set(_made(query.pipeline))
    fields = {**query_fields(query, collections), **collections[query.collection]}
    problems = []
    for name, value in _stages(query.pipeline):
        if name != "$lookup" or not isinstance(value.get("from"), str):
            continue
        local, foreign = value.get("localField"), value.get("foreignField")
        if not isinstance(local, str) or local.split(".")[0] in made:
            continue
        ours, theirs = (
            _held(kind)
            for kind in (
                fields.get(local, ""),
                collections[value["from"]].get(str(foreign), ""),
            )
        )
        if {ours, theirs} == {"objectId", "string"}:
            convert = "$toObjectId" if ours == "string" else "$toString"
            problems.append(
                f'"{local}" holds {ours} values and "{value["from"]}.{foreign}" '
                f"{theirs} values, so nothing would match: convert the first with "
                f"{convert} in a $set stage (use $convert with onError: null when "
                "some are not ids) and join on the result."
            )
    return problems


def _held(kind: str) -> str:
    kind = kind.split(" in ")[0]
    return kind.removeprefix("array<").removesuffix(">")


def unknown_fields(query: MongoQuery, fields: Fields) -> list[str]:
    """Paths the query reads that neither the collections nor the query's own
    stages have, in the order they are used."""
    made = set(_made(query.pipeline))
    roots = {path.split(".")[0] for path in fields} | made | {"_id"}
    if _reshapes(query.pipeline):
        roots |= {part for path in fields for part in path.split(".")}
        made = roots
    missing: dict[str, None] = {}
    for path in _read(query.pipeline):
        parts = [part for part in path.split(".") if not part.isdigit()]
        if not parts or parts[0] in made:
            continue
        plain = ".".join(parts)
        if parts[0] not in roots or len(parts) > 1 and not _inside_known(plain, fields):
            missing.setdefault(plain)
    return list(missing)


def _inside_known(path: str, fields: Fields) -> bool:
    if path in fields or path.startswith("_id."):
        return True
    # An object whose keys vary (or hold more than is listed) has no children.
    parents = [path.rsplit(".", i)[0] for i in range(1, path.count(".") + 1)]
    for parent in parents:
        if parent in fields:
            return not any(other.startswith(f"{parent}.") for other in fields)
    return False


def suggestions(path: str, fields: Fields) -> str:
    last = {p.split(".")[-1].lower(): p for p in fields}
    lowered = {p.lower(): p for p in fields}
    close = [
        lowered[m]
        for m in difflib.get_close_matches(path.lower(), lowered, n=3, cutoff=0.5)
    ]
    close += [
        last[m]
        for m in difflib.get_close_matches(
            path.split(".")[-1].lower(), last, n=2, cutoff=0.7
        )
    ]
    found = list(dict.fromkeys(close))[:3]
    return f" Did you mean: {', '.join(found)}?" if found else ""


def wrong_values(query: MongoQuery, fields: Fields) -> list[str]:
    """Comparisons that can never match, because the field holds another type."""
    made = set(_made(query.pipeline))
    if _reshapes(query.pipeline):
        return []
    problems: dict[str, None] = {}
    for path, value in _compared(query.pipeline):
        if path.split(".")[0] in made:
            continue
        held = _held(fields.get(path, ""))
        for one in value if isinstance(value, list) else [value]:
            if problem := _mismatch(path, held, one):
                problems.setdefault(problem)
    return list(problems)


def _mismatch(path: str, held: str, value: Any) -> str | None:
    if isinstance(value, str):
        if value.startswith("$"):
            return None
        if held == "date":
            shown = value if _ISO.match(value) else "2025-01-31"
            return (
                f'Field "{path}" holds dates: compare it with ISODate("{shown}"), '
                "not with a text."
            )
        if held == "objectId":
            shown = value if _HEX_ID.match(value) else "..."
            return f'Field "{path}" holds ids: compare it with ObjectId("{shown}").'
        if held in NUMBER_TYPES:
            return (
                f'Field "{path}" holds numbers: compare it with a number, not a text.'
            )
    elif isinstance(value, int | float) and not isinstance(value, bool):
        if held == "string":
            return f'Field "{path}" holds texts: compare it with a text, in quotes.'
        if held == "date":
            return f'Field "{path}" holds dates: compare it with ISODate("...").'
    return None


def _reshapes(pipeline: Any) -> bool:
    return any(name in RESHAPING for name, _ in _stages(pipeline))


def _stages(pipeline: Any) -> Iterator[tuple[str, Any]]:
    """Every stage, those of inner pipelines included."""
    for stage in pipeline if isinstance(pipeline, list) else []:
        [(name, value)] = stage.items()
        yield name, value
        if name == "$facet":
            for inner in value.values():
                yield from _stages(inner)
        elif isinstance(value, dict) and "pipeline" in value:
            yield from _stages(value["pipeline"])


def _made(pipeline: Any) -> Iterator[str]:
    """Names the query itself gives to fields. The order of stages is left
    aside, so a name made anywhere counts everywhere."""
    for name, value in _stages(pipeline):
        if name == "$count":
            yield str(value)
        elif name == "$sortByCount":
            yield "count"
        elif name in ("$addFields", "$set", "$group", "$facet"):
            yield from _roots(value)
        elif name in ("$bucket", "$bucketAuto", "$setWindowFields", "$fill"):
            yield from _roots(value.get("output") or {})
            yield "count"
        elif name == "$project":
            yield from _roots(k for k, v in value.items() if not _switch(v))
        elif name in ("$lookup", "$graphLookup") and not _plain_join(name, value):
            yield from _roots(str(value[k]) for k in ("as", "depthField") if k in value)
        elif name == "$unwind" and isinstance(value, dict):
            if index := value.get("includeArrayIndex"):
                yield str(index).split(".")[0]
        elif name == "$geoNear":
            yield from _roots(
                str(value[k]) for k in ("distanceField", "includeLocs") if k in value
            )


def _roots(names: Iterable[str]) -> Iterator[str]:
    for name in names:
        yield str(name).split(".")[0]


def _switch(value: Any) -> bool:
    """Whether a $project value only shows or hides the field."""
    return isinstance(value, bool | int | float)


def _read(pipeline: Any) -> Iterator[str]:
    """Every field path the query reads."""
    for name, value in _stages(pipeline):
        if name == "$match":
            yield from _filter_paths(value)
        elif name == "$sort" and isinstance(value, dict):
            yield from value
            yield from _expression_paths(list(value.values()))
        elif name == "$project":
            for key, inner in value.items():
                if _switch(inner):
                    yield key
                else:
                    yield from _expression_paths(inner)
        elif name in ("$lookup", "$graphLookup"):
            for key in (
                "localField",
                "foreignField",
                "connectFromField",
                "connectToField",
            ):
                if isinstance(value.get(key), str):
                    yield value[key]
            yield from _expression_paths([value.get("let"), value.get("startWith")])
        elif name == "$unset":
            continue
        elif name not in ("$facet", "$unionWith", "$search", "$vectorSearch", "$count"):
            yield from _expression_paths(value)


def _filter_paths(value: Any) -> Iterator[str]:
    for key, inner in value.items() if isinstance(value, dict) else []:
        if key in ("$and", "$or", "$nor") and isinstance(inner, list):
            for one in inner:
                yield from _filter_paths(one)
        elif key == "$expr":
            yield from _expression_paths(inner)
        # Asking whether a field exists is fine for one that doesn't.
        elif not key.startswith("$") and not (
            isinstance(inner, dict) and "$exists" in inner
        ):
            yield key


def _expression_paths(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        if value.startswith(("$$ROOT.", "$$CURRENT.")):
            yield value.split(".", 1)[1]
        elif value.startswith("$") and not value.startswith("$$") and len(value) > 1:
            yield value[1:]
    elif isinstance(value, list):
        for inner in value:
            yield from _expression_paths(inner)
    elif isinstance(value, dict) and "$literal" not in value:
        for inner in value.values():
            yield from _expression_paths(inner)


def _compared(pipeline: Any) -> Iterator[tuple[str, Any]]:
    for name, value in _stages(pipeline):
        if name == "$match":
            yield from _filter_comparisons(value)
        yield from _expression_comparisons(value)


def _filter_comparisons(value: Any) -> Iterator[tuple[str, Any]]:
    for key, inner in value.items() if isinstance(value, dict) else []:
        if key in ("$and", "$or", "$nor") and isinstance(inner, list):
            for one in inner:
                yield from _filter_comparisons(one)
        elif not key.startswith("$"):
            tests = inner.get("$not", inner) if isinstance(inner, dict) else inner
            if isinstance(tests, dict):
                for operator, against in tests.items():
                    if operator in COMPARISONS:
                        yield key, against
            else:
                yield key, tests


def _expression_comparisons(value: Any) -> Iterator[tuple[str, Any]]:
    if isinstance(value, list):
        for inner in value:
            yield from _expression_comparisons(inner)
    elif isinstance(value, dict):
        for key, inner in value.items():
            if key in COMPARISONS and isinstance(inner, list) and len(inner) == 2:
                for one, other in (inner, inner[::-1]):
                    if isinstance(one, str) and re.match(r"\$[^$]", one):
                        yield one[1:], other
            yield from _expression_comparisons(inner)
