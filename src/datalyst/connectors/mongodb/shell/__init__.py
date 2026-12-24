"""Reads the literal part of the MongoDB shell's language: objects, lists,
texts, numbers and constructors such as ``ISODate("2025-01-31")``.

This is a parser, not an interpreter. Nothing in a query is ever run as code:
variables, functions and anything else that isn't a plain value is refused.
"""

from datalyst.connectors.mongodb.shell.errors import ShellError
from datalyst.connectors.mongodb.shell.reader import Reader

__all__ = ["Reader", "ShellError"]
