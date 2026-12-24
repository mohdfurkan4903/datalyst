PEM_MAX_LENGTH = 64_000


def read_pem(text: str | None, kind: str) -> str | None:
    """A certificate or key as text; ``kind`` names it in the errors."""
    pem = (text or "").strip()
    if not pem:
        return None
    if len(pem) > PEM_MAX_LENGTH:
        raise ValueError(f"The {kind} is too large to be a PEM file.")
    if "-----BEGIN " not in pem or "-----END " not in pem:
        raise ValueError(
            f"The {kind} must be in PEM format (text starting with '-----BEGIN')."
        )
    return pem + "\n"
