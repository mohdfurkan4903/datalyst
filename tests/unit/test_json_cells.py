from decimal import Decimal

import pytest

from datalyst.core.models.json_cells import json_cell


@pytest.mark.parametrize(
    ("value", "sent"),
    [
        ("1.5", 1.5),
        ("100", 100),
        ("2025.00", 2025),
        ("0.10", 0.1),
        ("99999999999999.999", "99999999999999.999"),
        ("1234567890123456.78", "1234567890123456.78"),
        ("12345678901234567890", 12345678901234567890),
        # From dividing: rounded by the database already, and still a number.
        ("3.3333333333333333", 3.3333333333333335),
        ("176366841.42857142857", 176366841.42857143),
    ],
)
def test_decimals_are_sent_as_numbers_unless_that_changes_them(value, sent):
    cell = json_cell(Decimal(value))
    assert cell == sent and type(cell) is type(sent)
