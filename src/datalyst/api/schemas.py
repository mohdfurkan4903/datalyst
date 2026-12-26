from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    model_validator,
)

from datalyst.core.models import LLMDataPolicy, Role, User
from datalyst.core.names import Written


class LoginRequest(BaseModel):
    email: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: User


class PasswordChange(BaseModel):
    current_password: str
    new_password: str


class ExactFields(BaseModel):
    """Refuses fields it doesn't know. A misspelt ``open_to_all`` must not leave a
    source open to everyone without a word."""

    model_config = ConfigDict(extra="forbid")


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


class SourceConnectionTest(BaseModel):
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


class DescriptionUpdate(BaseModel):
    description: str | None = Field(default=None, max_length=2000)


class RelationshipUpdate(BaseModel):
    status: str = Field(pattern="^(active|rejected)$")


class RelationshipCreate(BaseModel):
    child: str
    parent: str


class TermUpdate(BaseModel):
    definition: Written = Field(min_length=1, max_length=2000)
    sql_hint: str | None = Field(default=None, max_length=2000)


class ExampleCreate(BaseModel):
    question: Written = Field(min_length=1, max_length=2000)
    sql: Written = Field(min_length=1, max_length=20000)


class AskRequest(BaseModel):
    question: Written = Field(min_length=1, max_length=2000)
    conversation_id: int | None = None


class AskAnywhereRequest(AskRequest):
    source_id: int | None = None


class MemoryCreate(BaseModel):
    text: Written = Field(min_length=1, max_length=1000)
    source_id: int | None = None


class MemoryUpdate(BaseModel):
    text: Written = Field(min_length=1, max_length=1000)


class ConversationUpdate(BaseModel):
    title: str


class QueryRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=20000)


class Feedback(BaseModel):
    value: Literal[-1, 1] | None = None
    note: str | None = Field(default=None, max_length=2000)


class UserCreate(BaseModel):
    email: EmailStr
    password: str
    name: str = Field(default="", max_length=200)
    role: Role = Role.ANALYST


class UserUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    role: Role | None = None
    active: bool | None = None
    password: str | None = None


class GroupCreate(BaseModel):
    name: str
    user_ids: list[int] = Field(default_factory=list)


class GroupUpdate(BaseModel):
    name: str | None = None
    user_ids: list[int] | None = None
    # The people the caller saw before choosing. With them, only what the caller
    # added and took out is changed, and what others changed meanwhile stays.
    known_user_ids: list[int] | None = None


class SetupRequest(BaseModel):
    email: EmailStr
    password: str
    name: str = Field(default="", max_length=200)


class SettingsUpdate(BaseModel):
    # A misspelt or missing "values" would otherwise save nothing and say nothing.
    model_config = ConfigDict(extra="forbid")

    values: dict[str, Any] = Field(default_factory=dict)
    reset: list[str] = Field(default_factory=list)


class ConnectionTest(BaseModel):
    target: Literal["llm", "describe", "embeddings", "voice"] = "llm"
