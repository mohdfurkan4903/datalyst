from dataclasses import dataclass, field

from datalyst.connectors.files.writing import Writing


@dataclass(frozen=True)
class ImportedTable:
    name: str
    rows: int
    columns: list[str]
    replaced: bool = False
    # What the person should know about how the file was read.
    notes: list[str] = field(default_factory=list)
    writing: Writing | None = None  # of a CSV file

    def summary(self) -> dict:
        return {
            "table": self.name,
            "rows": self.rows,
            "columns": self.columns,
            "replaced": self.replaced,
            "notes": self.notes,
        }
