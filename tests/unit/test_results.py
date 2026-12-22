import json
from datetime import timedelta

import pytest

from datalyst.core.models import QueryResult


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        (timedelta(hours=12, minutes=30), "12:30:00"),
        (timedelta(days=3, hours=2), "3 days 2:00:00"),
        (timedelta(days=1), "1 day 0:00:00"),
        (timedelta(hours=-5), "-5:00:00"),
        (timedelta(seconds=1.5), "0:00:01.500000"),
    ],
)
def test_durations_are_shown_as_people_write_them(value, shown):
    result = QueryResult(columns=["d"], rows=[[value]], row_count=1)
    assert json.loads(result.model_dump_json())["rows"] == [[shown]]
