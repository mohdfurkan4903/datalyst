import re
from typing import Literal

TypeFamily = Literal[
    "text", "integer", "decimal", "temporal", "uuid", "json", "boolean", "other"
]

MODIFIERS = ("unsigned", "zerofill")

FULL_NAMES: dict[TypeFamily, tuple[str, ...]] = {
    "text": ("enum", "set", "enum8", "enum16"),
    "integer": (
        "smallint",
        "integer",
        "bigint",
        "int",
        "tinyint",
        "mediumint",
        "hugeint",
        "ubigint",
        "uinteger",
        "usmallint",
        "utinyint",
        "long",  # MongoDB
        # ClickHouse
        *(f"int{bits}" for bits in (8, 16, 32, 64, 128, 256)),
        *(f"uint{bits}" for bits in (8, 16, 32, 64, 128, 256)),
    ),
    "uuid": ("uuid", "objectid"),
    "json": ("json", "jsonb"),
    "boolean": ("boolean", "bool"),
}

NAME_STARTS: dict[TypeFamily, tuple[str, ...]] = {
    "text": (
        "text",
        "tinytext",
        "mediumtext",
        "longtext",
        "character",
        "varchar",
        "char",
        "bpchar",
        "nvarchar",
        "nchar",
        "ntext",
        "clob",
        "nclob",
        "string",
        "fixedstring",
    ),
    "decimal": ("numeric", "decimal", "real", "double", "float", "money", "binary_"),
    "temporal": ("date", "time"),
}


def type_family(data_type: str) -> TypeFamily:
    """What a database's own type name, such as ``varchar(20)``, stands for."""
    name = _bare_name(data_type)
    if name == "number":  # Oracle's only number type; keys are often plain NUMBER
        return "decimal" if "," in data_type else "integer"
    for family, full_names in FULL_NAMES.items():
        if name in full_names:
            return family
    for family, starts in NAME_STARTS.items():
        if name.startswith(starts):
            return family
    return "other"


def _bare_name(data_type: str) -> str:
    # "string in items[]" is a field inside a list (MongoDB), "string | int" one
    # that holds either.
    name = re.split(r"\(| in | \| ", data_type)[0].lower()
    return " ".join(word for word in name.split() if word not in MODIFIERS)
