MAX_NOTE_LENGTH = 300


def one_line(note: str | None) -> str:
    note = " ".join((note or "").split())
    if len(note) > MAX_NOTE_LENGTH:
        note = note[: MAX_NOTE_LENGTH - 3] + "..."
    return note


def join_sections(*sections: str | None) -> str:
    """The sections that hold something, with an empty line between them."""
    return "\n\n".join(section for section in sections if section)
