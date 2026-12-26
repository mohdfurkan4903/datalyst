MAX_NOTE_LENGTH = 300
# A source has only one description, which can say more than that of a column.
MAX_SOURCE_NOTE_LENGTH = 2000


def one_line(note: str | None, max_length: int = MAX_NOTE_LENGTH) -> str:
    note = " ".join((note or "").split())
    if len(note) > max_length:
        note = note[: max_length - 3] + "..."
    return note


def about_source(description: str | None) -> str:
    if not description:
        return ""
    return f"About this data: {one_line(description, MAX_SOURCE_NOTE_LENGTH)}"


def join_sections(*sections: str | None) -> str:
    """The sections that hold something, with an empty line between them."""
    return "\n\n".join(section for section in sections if section)
