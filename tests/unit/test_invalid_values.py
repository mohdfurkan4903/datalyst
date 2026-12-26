"""People read what is wrong in words, not in the terms of the validation library."""

import re
from typing import Literal

import pytest
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from datalyst.core.invalid_values import reason


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="x", min_length=1, max_length=2000)
    code: str = Field(default="x", pattern="^[a-z]+$")
    count: int = Field(default=1, ge=1, le=9)
    share: float = 1.0
    vote: Literal[1, -1] = 1
    own: str = ""

    @field_validator("own")
    @classmethod
    def _own_check(cls, value: str) -> str:
        if value:
            raise ValueError("Not on Sundays.")
        return value


@pytest.mark.parametrize(
    ("sent", "expected"),
    [
        ({"name": ""}, "enter something"),
        ({"name": "x" * 2001}, "at most 2,000 characters"),
        ({"name": 5}, "must be text"),
        ({"code": "A1"}, "this can't be used here"),
        ({"count": 0}, "must be at least 1"),
        ({"count": 10}, "must be at most 9"),
        ({"count": "many"}, "must be a whole number"),
        ({"share": "many"}, "must be a number"),
        ({"vote": 3}, "must be 1 or -1"),
        ({"nme": "x"}, "there is no such field"),
        ({"own": "x"}, "Not on Sundays."),
    ],
)
def test_reasons(sent, expected):
    with pytest.raises(ValidationError) as raised:
        Form(**sent)
    [problem] = raised.value.errors()
    assert reason(problem) == expected
    assert not re.search(r"String should|Input should|\^", reason(problem))
