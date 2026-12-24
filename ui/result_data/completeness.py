def more_rows(result: dict) -> bool:
    """Whether the answer has only the first rows. Answers saved before long values
    were reported as cut say it with ``truncated``."""
    return bool(result.get("more_rows", result.get("truncated")))
