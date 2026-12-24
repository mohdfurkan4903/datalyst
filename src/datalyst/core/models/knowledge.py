from pydantic import BaseModel, Field


class ColumnDescription(BaseModel):
    description: str
    synonyms: list[str] = Field(default_factory=list)


class TableDescription(BaseModel):
    description: str
    synonyms: list[str] = Field(default_factory=list)
    example_questions: list[str] = Field(default_factory=list)
    columns: dict[str, ColumnDescription] = Field(default_factory=dict)


class GlossaryTerm(BaseModel):
    id: int | None = None
    term: str
    definition: str
    sql_hint: str | None = None
    created_by: str | None = None


class VerifiedQuery(BaseModel):
    id: int | None = None
    question: str
    sql: str
    tables: list[str] = Field(default_factory=list)
    status: str = "approved"
    created_by: str | None = None


class ValueHint(BaseModel):
    term: str
    table: str
    column: str
    value: str
    score: float

    @property
    def text(self) -> str:
        literal = self.value.replace("'", "''")
        return f"\"{self.term}\" matches {self.table}.{self.column} = '{literal}'"
