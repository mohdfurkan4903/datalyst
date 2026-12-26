import re
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

# Speakers of Pocket TTS that may be used commercially. Some of its others may not.
SPEAKERS = ("alba", "marius", "javert", "mary", "michael", "jane")


class Settings(BaseModel):
    """Runtime options. Field names are ``<section>_<key>`` of an ``Option``."""

    model_config = ConfigDict(extra="forbid")

    llm_provider: str = "openai"
    llm_model: str = "gpt-4.1-mini"
    llm_api_key: SecretStr | None = None
    llm_base_url: str | None = None
    llm_temperature: float = Field(default=0.0, ge=0, le=2)
    llm_timeout_seconds: float = Field(default=60, gt=0)
    llm_max_retries: int = Field(default=2, ge=0)

    describe_enabled: bool = True
    describe_sample_rows: int = Field(default=5, ge=0, le=20)
    describe_provider: str | None = None
    describe_model: str | None = None
    describe_api_key: SecretStr | None = None
    describe_base_url: str | None = None

    embeddings_provider: str | None = None
    embeddings_model: str | None = None
    embeddings_api_key: SecretStr | None = None
    embeddings_base_url: str | None = None
    embeddings_columns: bool = True

    agent_max_attempts: int = Field(default=3, ge=1)
    agent_rewrite_question: bool = True

    answers_in_words: bool = True

    retrieval_search_above_tables: int = Field(default=30, ge=0)
    retrieval_top_k: int = Field(default=10, ge=1)
    retrieval_max_tables: int = Field(default=20, ge=1)
    retrieval_candidates: int = Field(default=30, ge=1)
    retrieval_select_above: int = Field(default=12, ge=1)

    query_timeout_seconds: float = Field(default=30, gt=0)
    query_max_rows: int = Field(default=1000, gt=0)
    query_pool_min_size: int = Field(default=1, ge=0)
    query_pool_max_size: int = Field(default=5, ge=1)
    query_sample_values: bool = True

    sync_batch_size: int = Field(default=200, ge=1)
    sync_profile_sample_rows: int = Field(default=500, ge=10)
    sync_profile_max_age_hours: float = Field(default=24, gt=0)
    sync_poll_interval_seconds: float = Field(default=2.0, gt=0)
    sync_lease_seconds: int = Field(default=300, ge=60)

    memory_enabled: bool = True
    memory_learn: bool = True
    memory_turns: int = Field(default=6, ge=0, le=20)
    memory_max_items: int = Field(default=50, ge=1, le=500)

    voice_enabled: bool = True
    voice_provider: str | None = None
    voice_model: str | None = None
    voice_api_key: SecretStr | None = None
    voice_base_url: str | None = None
    voice_language: str | None = Field(default=None, pattern=r"^([a-z]{2,3})?$")

    reading_enabled: bool = True
    reading_url: str | None = None
    reading_speaker: str = Field(default="alba", pattern=f"^({'|'.join(SPEAKERS)})$")

    files_dir: str = "data/files"
    files_max_upload_mb: int = Field(default=200, ge=1)
    files_user_uploads: bool = True
    files_max_user_sources: int = Field(default=10, ge=1)
    files_read_scans: bool = False

    auth_token_minutes: int = Field(default=480, ge=5)

    tracing_enabled: bool = True
    tracing_record_prompts: bool = True
    tracing_keep_days: int = Field(default=14, ge=1)

    mcp_enabled: bool = True
    mcp_max_rows: int = Field(default=200, ge=1, le=10_000)
    mcp_token_max_days: int = Field(default=365, ge=1, le=3650)
    mcp_oauth_enabled: bool = True
    mcp_public_url: str | None = None

    @field_validator("mcp_public_url")
    @classmethod
    def _keep_scheme_and_host(cls, value: str | None) -> str | None:
        """Only scheme and host: OAuth addresses hang off the site's root."""
        if not value or not value.strip():
            return None
        parts = urlsplit(value.strip().rstrip("/"))
        if (
            parts.scheme not in ("http", "https")
            or not re.fullmatch(r"[A-Za-z0-9.:\[\]-]+", parts.netloc)
            or parts.path
            or parts.query
            or parts.fragment
        ):
            raise ValueError(
                "use the site's address without a path, such as "
                "https://datalyst.example.com"
            )
        return f"{parts.scheme}://{parts.netloc.lower()}"

    def describe_settings(self) -> "Settings":
        """The settings for background descriptions: the describe model if set."""
        if not self.describe_provider:
            return self
        return self.model_copy(
            update={
                "llm_provider": self.describe_provider,
                "llm_model": self.describe_model or self.llm_model,
                "llm_api_key": self.describe_api_key,
                "llm_base_url": self.describe_base_url,
            }
        )
