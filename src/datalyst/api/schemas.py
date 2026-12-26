import json
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

from datalyst.config.settings import SPEAKERS
from datalyst.core.models import LLMDataPolicy, Role, User
from datalyst.core.names import Written
from datalyst.llm.reading_aloud import LONGEST_TEXT


class ExactFields(BaseModel):
    """What someone sends. Refuses fields it doesn't know: a misspelt ``open_to_all``
    must not leave a source open to everyone without a word."""

    model_config = ConfigDict(extra="forbid")

    @field_validator("*", mode="before")
    @classmethod
    def _refuse_broken_text(cls, value: Any) -> Any:
        """Half an emoji can't be stored, or even written to the log."""
        if isinstance(value, str | dict | list):
            try:
                json.dumps(value, ensure_ascii=False).encode()
            except UnicodeEncodeError:
                raise ValueError("a character in it is broken") from None
        return value


class LoginRequest(ExactFields):
    email: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: User


class PasswordChange(ExactFields):
    current_password: str
    new_password: str


class SourceCreate(ExactFields):
    """A new database: either just an address (``url``), or ``connection`` with
    TLS, SSH tunnel and cloud sign-in settings as well."""

    name: str = Field(max_length=200)
    url: str | None = None
    # Checked once merged with the stored secrets (core.connection.merge_secrets).
    connection: dict[str, Any] | None = None
    include_schemas: list[str] = Field(default_factory=list)
    llm_data_policy: LLMDataPolicy = LLMDataPolicy.ROWS
    sync_interval_seconds: int = Field(default=300, ge=60)
    open_to_all: bool = True

    @model_validator(mode="after")
    def _one_connection(self) -> "SourceCreate":
        if (self.url is None) == (self.connection is None):
            raise ValueError("Send either url or connection.")
        return self


class SourceConnectionTest(ExactFields):
    # A full connection, or, with source_id, an edit of that source's one.
    connection: dict[str, Any]
    include_schemas: list[str] = Field(default_factory=list)
    # When editing a source: keys and passwords left out are taken from it.
    source_id: int | None = None


class SourceAccessUpdate(ExactFields):
    open_to_all: bool  # never guessed: a wrong guess would show data to everyone
    user_ids: list[int] = Field(default_factory=list)
    # Left out by programs that don't know groups: the groups stay as they are.
    group_ids: list[int] | None = None
    # Who was chosen when the caller looked. With them, only what the caller added
    # and took out is changed, and what others changed meanwhile stays.
    known_user_ids: list[int] | None = None
    known_group_ids: list[int] | None = None


class SourceUpdate(ExactFields):
    """``url`` replaces only the address. ``connection`` replaces the whole
    connection, except that secrets left out (null) keep their stored values
    and an empty string removes one."""

    url: str | None = None
    # Checked once merged with the stored secrets (core.connection.merge_secrets).
    connection: dict[str, Any] | None = None
    include_schemas: list[str] | None = None
    llm_data_policy: LLMDataPolicy | None = None
    sync_interval_seconds: int | None = Field(default=None, ge=60)


class DescriptionUpdate(ExactFields):
    # Always sent, as null removes the one there is.
    description: str | None = Field(max_length=2000)


class AdminWords(ExactFields):
    text: Written = Field(min_length=1, max_length=20000)


class CheckedDescription(ExactFields):
    """Of the source itself without a ``table``, of the table without a ``column``."""

    table: str | None = None
    column: str | None = None
    text: Written = Field(min_length=1, max_length=2000)


class CheckedTerm(ExactFields):
    term: Written = Field(min_length=1, max_length=200)
    definition: Written = Field(min_length=1, max_length=2000)


class CheckedLink(ExactFields):
    child: str
    parent: str


class CheckedSuggestions(ExactFields):
    descriptions: list[CheckedDescription] = Field(default_factory=list)
    terms: list[CheckedTerm] = Field(default_factory=list)
    links: list[CheckedLink] = Field(default_factory=list)


class RelationshipUpdate(ExactFields):
    status: str = Field(pattern="^(active|rejected)$")


class RelationshipCreate(ExactFields):
    child: str
    parent: str


class TermUpdate(ExactFields):
    definition: Written = Field(min_length=1, max_length=2000)
    sql_hint: str | None = Field(default=None, max_length=2000)


class ExampleCreate(ExactFields):
    question: Written = Field(min_length=1, max_length=2000)
    sql: Written = Field(min_length=1, max_length=20000)


class AskRequest(ExactFields):
    question: Written = Field(min_length=1, max_length=2000)
    conversation_id: int | None = None


class AskAnywhereRequest(AskRequest):
    source_id: int | None = None


class MemoryCreate(ExactFields):
    text: Written = Field(min_length=1, max_length=1000)
    source_id: int | None = None


class MemoryUpdate(ExactFields):
    text: Written = Field(min_length=1, max_length=1000)


class ConversationUpdate(ExactFields):
    title: str


class QueryRequest(ExactFields):
    sql: str = Field(min_length=1, max_length=20000)


class ReadAloudRequest(ExactFields):
    text: str = Field(min_length=1, max_length=LONGEST_TEXT)
    speaker: Literal[SPEAKERS] | None = None  # none: the one the admin chose


class Feedback(ExactFields):
    value: Literal[-1, 1] | None = None
    note: str | None = Field(default=None, max_length=2000)


class UserCreate(ExactFields):
    email: EmailStr
    password: str
    name: str = Field(default="", max_length=200)
    role: Role = Role.ANALYST


class UserUpdate(ExactFields):
    email: EmailStr | None = None
    name: str | None = Field(default=None, max_length=200)
    role: Role | None = None
    active: bool | None = None
    password: str | None = None


class GroupCreate(ExactFields):
    name: str
    user_ids: list[int] = Field(default_factory=list)


class GroupUpdate(ExactFields):
    name: str | None = None
    user_ids: list[int] | None = None
    # The people the caller saw before choosing. With them, only what the caller
    # added and took out is changed, and what others changed meanwhile stays.
    known_user_ids: list[int] | None = None


class SetupRequest(ExactFields):
    email: EmailStr
    password: str
    name: str = Field(default="", max_length=200)


class SettingsUpdate(ExactFields):
    values: dict[str, Any] = Field(default_factory=dict)
    reset: list[str] = Field(default_factory=list)


class ConnectionTest(ExactFields):
    target: Literal["llm", "describe", "embeddings", "voice", "reading"] = "llm"
