"""Checks a pipeline's field names and values against what a collection holds.

MongoDB doesn't mind a field that doesn't exist, or a date compared with a
text: it answers with nothing, which looks like a real answer. These checks
turn such mistakes into errors, so they get corrected."""

from datalyst.connectors.mongodb.fields.available import (
    Fields,
    joined_collections,
    query_fields,
)
from datalyst.connectors.mongodb.fields.suggestions import suggestions
from datalyst.connectors.mongodb.fields.unknown_fields import unknown_fields
from datalyst.connectors.mongodb.fields.wrong_joins import wrong_joins
from datalyst.connectors.mongodb.fields.wrong_values import wrong_values

__all__ = [
    "Fields",
    "joined_collections",
    "query_fields",
    "suggestions",
    "unknown_fields",
    "wrong_joins",
    "wrong_values",
]
