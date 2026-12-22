from datalyst.connectors.validation import SelectOnlyValidator

# Functions that reach outside the database (some exist only in the sqlite3
# shell or in extensions) or exist to make huge values.
FORBIDDEN_FUNCTIONS = frozenset(
    {
        "load_extension",
        "readfile",
        "writefile",
        "edit",
        "fts3_tokenizer",
        "randomblob",
        "zeroblob",
    }
)
FORBIDDEN_PREFIXES = ("pragma_",)


class SQLiteQueryValidator(SelectOnlyValidator):
    def __init__(self) -> None:
        super().__init__("sqlite", FORBIDDEN_FUNCTIONS, FORBIDDEN_PREFIXES)
