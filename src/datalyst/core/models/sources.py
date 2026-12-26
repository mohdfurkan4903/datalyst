from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class LLMDataPolicy(StrEnum):
    ROWS = "rows"
    STATS = "stats"
    NAMES = "names"


class SourceStatus(StrEnum):
    NEW = "new"
    READY = "ready"
    SYNCING = "syncing"
    ERROR = "error"


class DataSourceInfo(BaseModel):
    id: int
    name: str
    kind: str
    description: str | None = None
    owner_id: int | None = None
    include_schemas: list[str] = Field(default_factory=list)
    llm_data_policy: LLMDataPolicy = LLMDataPolicy.ROWS
    open_to_all: bool = True
    sync_interval_seconds: int = 300
    catalog_version: int = 0
    status: SourceStatus = SourceStatus.NEW
    status_detail: str | None = None
    last_synced_at: datetime | None = None
    last_checked_at: datetime | None = None
    next_check_at: datetime | None = None
    created_at: datetime | None = None


class SourceAccess(BaseModel):
    """Who may use a source: everyone, or only the users and groups picked."""

    open_to_all: bool = True
    user_ids: list[int] = Field(default_factory=list)
    group_ids: list[int] = Field(default_factory=list)


class SyncSummary(BaseModel):
    tables: int = 0
    added: list[str] = Field(default_factory=list)
    altered: list[str] = Field(default_factory=list)
    removed: list[str] = Field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.added or self.altered or self.removed)

    def merge(self, other: "SyncSummary") -> "SyncSummary":
        return SyncSummary(
            tables=self.tables + other.tables,
            added=sorted({*self.added, *other.added}),
            altered=sorted({*self.altered, *other.altered}),
            removed=sorted({*self.removed, *other.removed}),
        )
