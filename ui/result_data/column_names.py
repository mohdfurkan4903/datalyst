def unique_names(columns: list[str]) -> list[str]:
    """Column names with repeats numbered: a query may return two columns called
    "name", but tables and charts need each name once."""
    columns = [column.strip() or "column" for column in columns]
    taken = set(columns)
    names: list[str] = []
    for column in columns:
        name, number = column, 1
        while name in names or (number > 1 and name in taken):
            number += 1
            name = f"{column} ({number})"
        names.append(name)
    return names
