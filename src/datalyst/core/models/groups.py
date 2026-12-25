from pydantic import BaseModel, Field


class Group(BaseModel):
    """People who get access to data sources together, such as a department."""

    id: int
    name: str
    user_ids: list[int] = Field(default_factory=list)
    source_ids: list[int] = Field(default_factory=list)
