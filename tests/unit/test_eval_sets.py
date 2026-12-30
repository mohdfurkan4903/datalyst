import pytest
import sqlglot

from evals import datasets
from evals.cases import load_terms


@pytest.mark.parametrize("cases", [datasets.erp_cases(), datasets.shop_cases()])
def test_every_case_has_its_own_id_and_a_readable_query(cases):
    assert len({case.id for case in cases}) == len(cases)
    for case in cases:
        assert case.question
        assert sqlglot.parse_one(case.sql, read="postgres")


def test_the_shop_set_defines_revenue():
    assert "paid and shipped" in load_terms(datasets.SHOP_SET)["revenue"]
