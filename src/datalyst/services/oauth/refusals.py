class OAuthError(Exception):
    """A refusal, with the error code the OAuth standards name for it."""

    def __init__(self, error: str, description: str, status: int = 400) -> None:
        super().__init__(description)
        self.error = error
        self.description = description
        self.status = status


def invalid_grant() -> OAuthError:
    # One message for every cause, so that it tells a thief nothing.
    return OAuthError(
        "invalid_grant", "The code or token is invalid, expired or already used."
    )
