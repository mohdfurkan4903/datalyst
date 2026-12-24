LEAST_CONFIDENCE = 0.8  # a link found with less certainty than this is not used


def is_sure(link: dict) -> bool:
    return link["confidence"] >= LEAST_CONFIDENCE


def is_used(link: dict) -> bool:
    """Whether Datalyst combines tables by this link."""
    return link["status"] == "active" and is_sure(link)


def link_title(link: dict) -> str:
    return f"{link['child']} → {link['parent']}"
