def containing(text: str | None) -> str | None:
    """The pattern for ILIKE that finds this text anywhere; None searches nothing."""
    if not text:
        return None
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"
