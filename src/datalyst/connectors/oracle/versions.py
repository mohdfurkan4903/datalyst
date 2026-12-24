PRODUCT_NAMES = {12: "12c", 18: "18c", 19: "19c", 21: "21c", 23: "23ai"}


def product_name(version: str) -> str:
    """The product name for a version such as 19.3.0.0.0."""
    numbers = [int(part) for part in version.split(".")[:2] if part.isdigit()]
    major, minor = [*numbers, 0, 0][:2]
    if major == 23 and minor >= 26:
        return f"{minor}ai"
    return PRODUCT_NAMES.get(major, "")
