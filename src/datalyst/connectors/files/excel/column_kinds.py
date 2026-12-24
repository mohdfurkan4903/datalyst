from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Any

MAX_INTEGER = 2**63 - 1


@dataclass
class ColumnKinds:
    """What one column holds, learned in a first pass over the sheet."""

    kinds: set[type] = field(default_factory=set)
    only_midnight: bool = True
    too_big: bool = False

    def add(self, value: Any) -> None:
        self.kinds.add(type(value))
        if isinstance(value, datetime) and (value.time() != time(0) or value.tzinfo):
            self.only_midnight = False
        if type(value) is int and abs(value) > MAX_INTEGER:
            self.too_big = True

    @property
    def is_empty(self) -> bool:
        return not self.kinds

    def sql_type(self) -> str:
        if self.is_empty:
            return "VARCHAR"
        if self.kinds <= {bool}:
            return "BOOLEAN"
        if self.kinds <= {int}:
            return "DOUBLE" if self.too_big else "BIGINT"
        if self.kinds <= {int, float}:
            return "DOUBLE"
        if self.kinds <= {datetime, date}:
            return "DATE" if self.only_midnight else "TIMESTAMP"
        if self.kinds <= {time}:
            return "TIME"
        return "VARCHAR"
