from enum import StrEnum

from pydantic import BaseModel, Field

from datalyst.core.models.columns import Column


class TableKind(StrEnum):
    TABLE = "table"
    VIEW = "view"
    MATERIALIZED_VIEW = "materialized_view"


class TableRef(BaseModel, frozen=True):
    schema_name: str
    name: str

    @property
    def qualified_name(self) -> str:
        return f"{self.schema_name}.{self.name}"

    @classmethod
    def parse(cls, qualified_name: str) -> "TableRef":
        schema_name, _, name = qualified_name.partition(".")
        return cls(schema_name=schema_name, name=name)


class ColumnRef(BaseModel, frozen=True):
    table: TableRef
    column: str

    @property
    def qualified_name(self) -> str:
        return f"{self.table.qualified_name}.{self.column}"


class TableFingerprint(BaseModel):
    table: TableRef
    kind: TableKind
    fingerprint: str
    row_estimate: int | None = None


class ForeignKey(BaseModel):
    column: str
    references_table: str
    references_column: str


class Table(BaseModel):
    schema_name: str
    name: str
    kind: TableKind = TableKind.TABLE
    row_estimate: int | None = None
    description: str | None = None
    synonyms: list[str] = Field(default_factory=list)
    example_questions: list[str] = Field(default_factory=list)
    columns: list[Column] = Field(default_factory=list)
    primary_key: list[str] = Field(default_factory=list)
    foreign_keys: list[ForeignKey] = Field(default_factory=list)

    @property
    def qualified_name(self) -> str:
        return f"{self.schema_name}.{self.name}"

    @property
    def ref(self) -> TableRef:
        return TableRef(schema_name=self.schema_name, name=self.name)


class DataSchema(BaseModel):
    description: str | None = None  # a person's words about the whole source
    tables: list[Table] = Field(default_factory=list)

    def get_table(self, qualified_name: str) -> Table | None:
        target = qualified_name.casefold()
        return next(
            (t for t in self.tables if t.qualified_name.casefold() == target), None
        )
