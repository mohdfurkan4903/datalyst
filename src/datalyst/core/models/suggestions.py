"""What an admin said about a source, sorted into the places where it is kept. Nothing
is saved until the admin has checked it."""

from pydantic import BaseModel, Field


class SuggestedDescription(BaseModel):
    """Of the source itself without a ``table``, of the table without a ``column``."""

    table: str | None = None
    column: str | None = None
    text: str
    current: str | None = None  # what it would replace


class SuggestedTerm(BaseModel):
    term: str
    definition: str
    current: str | None = None
    sql_hint: str | None = None  # the query the saved term has, which stays


class SuggestedLink(BaseModel):
    """Two columns, such as public.orders.customer_id and public.customers.id."""

    child: str
    parent: str


class Suggestions(BaseModel):
    descriptions: list[SuggestedDescription] = Field(default_factory=list)
    terms: list[SuggestedTerm] = Field(default_factory=list)
    links: list[SuggestedLink] = Field(default_factory=list)
    # What was said about things this source doesn't have.
    not_placed: list[str] = Field(default_factory=list)
