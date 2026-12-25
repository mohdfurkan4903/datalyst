"""What the Data page and a refresh tell about the files of a bucket."""

from collections.abc import Mapping
from typing import Any

from datalyst.connectors.s3.readable_files import is_pdf
from datalyst.connectors.s3.state import FileState, TableState

MOST_PROBLEMS_IN_MESSAGE = 5


def describe_tables(tables: Mapping[str, TableState]) -> list[dict[str, Any]]:
    return [
        {
            "table": name,
            "files": len(table["files"]),
            "first": table["files"][0],
            "note": table.get("note", ""),
        }
        for name, table in sorted(tables.items())
    ]


def describe_pdfs(files: Mapping[str, FileState]) -> list[dict[str, Any]]:
    return [
        {
            "key": key,
            "version": file["version"],
            "checked": file["checked"] == file["version"],
        }
        for key, file in sorted(files.items())
        if is_pdf(key)
    ]


def describe_problems(files: Mapping[str, FileState]) -> list[dict[str, Any]]:
    return [
        {"key": key, "problem": file["problem"]}
        for key, file in sorted(files.items())
        if file.get("problem")
    ]


def problem_messages(files: Mapping[str, FileState]) -> list[str]:
    """The first ones, and how many more there are."""
    messages = [
        f"{key}: {file['problem']}"
        for key, file in files.items()
        if file.get("problem")
    ]
    more = len(messages) - MOST_PROBLEMS_IN_MESSAGE
    if more <= 0:
        return messages
    return [*messages[:MOST_PROBLEMS_IN_MESSAGE], f"And {more} more files."]
