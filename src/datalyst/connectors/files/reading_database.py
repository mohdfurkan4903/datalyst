from pathlib import Path

import duckdb

from datalyst.connectors.files.sql_text import literal


def reading_db(*folders: Path | str) -> duckdb.DuckDBPyConnection:
    """A database that can open files in these folders and nothing else: no other
    file, no address, no extension."""
    db = duckdb.connect(":memory:")
    allowed = ", ".join(f"'{literal(Path(f).resolve())}'" for f in folders)
    for setting in (
        "memory_limit = '2GB'",
        f"temp_directory = '{literal(Path(folders[0]).resolve())}'",
        "autoinstall_known_extensions = false",
        "autoload_known_extensions = false",
        f"allowed_directories = [{allowed}]",
        "enable_external_access = false",
        "lock_configuration = true",
    ):
        db.execute(f"SET {setting}")
    return db
