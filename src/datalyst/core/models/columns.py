from enum import StrEnum

from pydantic import BaseModel, Field


class SemanticType(StrEnum):
    IDENTIFIER = "identifier"
    CATEGORY = "category"
    BOOLEAN_FLAG = "boolean_flag"
    EMAIL = "email"
    URL = "url"
    PHONE = "phone"
    UUID = "uuid"
    IP_ADDRESS = "ip_address"
    DATE_TEXT = "date_text"
    NUMERIC_TEXT = "numeric_text"
    MONEY = "money"
    MONEY_CENTS = "money_cents"
    PERCENT = "percent"
    QUANTITY = "quantity"
    COUNTRY_CODE = "country_code"
    CURRENCY_CODE = "currency_code"
    FREE_TEXT = "free_text"
    JSON = "json"


class ValueCount(BaseModel):
    value: str
    count: int


class ColumnProfile(BaseModel):
    sampled_rows: int = 0
    null_fraction: float | None = None
    distinct_count: float | None = None
    unique: bool = False
    min_value: str | None = None
    max_value: str | None = None
    average_length: float | None = None
    examples: list[str] = Field(default_factory=list)
    top_values: list[ValueCount] = Field(default_factory=list)
    semantic_type: SemanticType | None = None
    format: str | None = None
    json_keys: list[str] = Field(default_factory=list)


class Column(BaseModel):
    name: str
    data_type: str
    nullable: bool = True
    description: str | None = None
    sample_values: list[str] = Field(default_factory=list)
    synonyms: list[str] = Field(default_factory=list)
    profile: ColumnProfile | None = None


class ColumnStats(BaseModel):
    column: str
    null_fraction: float | None = None
    distinct: float | None = None
    common_values: list[str] = Field(default_factory=list)
    common_frequencies: list[float] = Field(default_factory=list)
    histogram_bounds: list[str] = Field(default_factory=list)
    average_width: int | None = None
    correlation: float | None = None
