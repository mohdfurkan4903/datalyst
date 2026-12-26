from datetime import datetime

from pydantic import BaseModel


class AuditEntry(BaseModel):
    """Something a person did that others may have to look up later."""

    id: int
    at: datetime
    person: str
    action: str
    target: str = ""
    details: str = ""
    reference: str | None = None  # the request's, as in the API's log
