from datalyst.connectors.mongodb.fields.available import Fields
from datalyst.connectors.mongodb.fields.names_made import names_made
from datalyst.connectors.mongodb.fields.paths_read import paths_read
from datalyst.connectors.mongodb.fields.stages import replaces_the_document
from datalyst.connectors.mongodb.query import MongoQuery


def unknown_fields(query: MongoQuery, fields: Fields) -> list[str]:
    """Paths the query reads that neither the collections nor the query's own
    stages have, in the order they are used."""
    made_by_query = names_made(query.pipeline)
    if replaces_the_document(query.pipeline):
        # Any inner field may be at the top now, with anything below it.
        made_by_query |= {name for path in fields for name in path.split(".")}
    top_names = {path.split(".")[0] for path in fields} | {"_id"}

    unknown: list[str] = []
    for path in paths_read(query.pipeline):
        names = [name for name in path.split(".") if not name.isdigit()]
        if not names or names[0] in made_by_query:
            continue
        path_without_positions = ".".join(names)
        is_top_name = len(names) == 1 and names[0] in top_names
        if not is_top_name and not _is_known(path_without_positions, fields):
            unknown.append(path_without_positions)
    return list(dict.fromkeys(unknown))


def _is_known(path: str, fields: Fields) -> bool:
    if path in fields or path.startswith("_id."):
        return True
    parent = _nearest_known_parent(path, fields)
    if parent is None:
        return False
    # An object whose keys vary (or hold more than is listed) has no children.
    has_listed_children = any(other.startswith(f"{parent}.") for other in fields)
    return not has_listed_children


def _nearest_known_parent(path: str, fields: Fields) -> str | None:
    while "." in path:
        path = path.rsplit(".", 1)[0]
        if path in fields:
            return path
    return None
