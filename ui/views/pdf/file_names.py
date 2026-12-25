CHECKED_TABLES = ".json"  # added to the name of a PDF whose tables were approved


def is_pdf(name: str) -> bool:
    return name.lower().endswith(".pdf")


def name_once_checked(name: str) -> str:
    return name + CHECKED_TABLES


def shown_name(name: str) -> str:
    """The file's own name, also once its tables were approved."""
    is_checked = name.lower().endswith(f".pdf{CHECKED_TABLES}")
    return name.removesuffix(CHECKED_TABLES) if is_checked else name
