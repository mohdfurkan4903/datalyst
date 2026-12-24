from pydantic import BaseModel, Field


class GoogleSheet(BaseModel):
    id: str = Field(min_length=20, max_length=200, pattern=r"^[A-Za-z0-9_-]+$")
    # From File, Share, Publish to web: its id opens nothing else.
    published: bool = False


class GoogleSheets(BaseModel):
    """The spreadsheets a source is fetched from."""

    sheets: list[GoogleSheet] = Field(min_length=1)
    # The JSON key of a service account. Without it, the sheets are shared by link.
    key: str | None = None
