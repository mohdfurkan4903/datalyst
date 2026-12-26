from dataclasses import dataclass, field

from datalyst.connectors.files.writing import Writing

# Raised when Excel files are read into other tables or columns than before, so that
# those fetched from elsewhere are read again. Otherwise old and new names would mix.
EXCEL_READING = 2


@dataclass(frozen=True)
class ImportedTable:
    name: str
    rows: int
    columns: list[str]
    replaced: bool = False
    # What the person should know about how the file was read.
    notes: list[str] = field(default_factory=list)
    writing: Writing | None = None  # of a CSV file
    # Tells the tables of one workbook apart: the sheet, or a number. Empty for the
    # main table of the only sheet, which is named after the file.
    place: str = ""

    def summary(self) -> dict:
        return {
            "table": self.name,
            "rows": self.rows,
            "columns": self.columns,
            "replaced": self.replaced,
            "notes": self.notes,
        }
