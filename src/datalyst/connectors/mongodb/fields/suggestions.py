from difflib import get_close_matches

from datalyst.connectors.mongodb.fields.available import Fields

MOST_SUGGESTIONS = 3


def suggestions(path: str, fields: Fields) -> str:
    """ " Did you mean: ...?", or nothing when no field is close."""
    wanted = path.lower()
    by_path = {field.lower(): field for field in fields}
    by_last_name = {_last_name(field.lower()): field for field in fields}

    similar_paths = get_close_matches(wanted, by_path, n=3, cutoff=0.5)
    similar_names = get_close_matches(_last_name(wanted), by_last_name, n=2, cutoff=0.7)
    similar = [by_path[found] for found in similar_paths]
    similar += [by_last_name[found] for found in similar_names]
    if not similar:
        return ""
    without_repeats = list(dict.fromkeys(similar))
    return f" Did you mean: {', '.join(without_repeats[:MOST_SUGGESTIONS])}?"


def _last_name(path: str) -> str:
    return path.split(".")[-1]
