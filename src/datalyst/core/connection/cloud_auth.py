from enum import StrEnum

from pydantic import BaseModel, Field


class CloudProvider(StrEnum):
    AWS = "aws"
    AZURE = "azure"
    GCP = "gcp"


class CloudAuth(BaseModel):
    """Signing in with a short-lived cloud token instead of a stored password."""

    provider: CloudProvider
    # AWS only; worked out from an RDS host name when left empty.
    region: str | None = Field(default=None, max_length=40)
