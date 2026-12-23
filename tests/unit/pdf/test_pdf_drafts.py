import pytest

from datalyst.pdf.drafts.detached_symbols import rejoin_detached_symbols
from datalyst.pdf.drafts.header import column_titles, count_header_rows
from datalyst.pdf.drafts.number_columns import normalize_number_column
from datalyst.pdf.drafts.page_joining import join_pages
from datalyst.pdf.drafts.separator_repair import repair_separators
from datalyst.pdf.drafts.symbol_repair import repair_symbols
from datalyst.pdf.drafts.table_naming import describe_table, name_table
from datalyst.pdf.page_content import LEFT, Grid


def _nothing_covered(rows):
    return [[None] * len(row) for row in rows]


def _grid(rows, page=1, **values):
    return Grid(page, rows, _nothing_covered(rows), left=0, right=100, **values)


def _column(*values):
    return [[value] for value in values]


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        ([["Item", "2025"], ["Rent", "100"]], 1),
        ([["Rent", "100"], ["Power", "30"]], 0),
        ([["", "Sales", ""], ["Shop", "May", "June"], ["Pune", "1", "2"]], 2),
        ([["01/02/2026", "Tea"], ["02/02/2026", "Milk"], ["03/02/2026", "Ink"]], 0),
        ([["Name", "City"], ["Asha", "Pune"]], 1),
    ],
)
def test_header_rows_are_counted(rows, expected):
    assert count_header_rows(rows, _nothing_covered(rows)) == expected


def test_a_name_over_several_columns_belongs_to_each():
    header = [["", "Sales", ""], ["Shop", "May", "June"]]
    covered = [[None, None, LEFT], [None, None, None]]
    assert column_titles(header, covered, 3) == ["Shop", "Sales May", "Sales June"]


def test_symbols_in_their_own_column_go_back_to_the_number():
    rows = [["Rent", "$", "(100", ")"], ["Power", "$", "30", ""]]
    rejoin_detached_symbols(rows)
    assert rows == [["Rent", "", "$(100)", ""], ["Power", "", "$30", ""]]


def test_a_number_column_is_written_as_numbers():
    rows = _column("(1,234)", "₹ 12,34,567.00", "nil", "-", "")
    assert normalize_number_column(rows, 0, "amount") == []
    assert rows == _column("-1,234", "₹1234567.00", "0", "", "")


def test_a_column_of_texts_stays_as_it_is():
    rows = _column("Pune", "-", "4")
    assert normalize_number_column(rows, 0, "city") == []
    assert rows == _column("Pune", "-", "4")


def test_values_that_are_no_numbers_are_named():
    rows = _column(*"123456789", "about 7")
    [doubt] = normalize_number_column(rows, 0, "amount")
    assert doubt.startswith('amount: "about 7" can\'t be read as a number.')


def test_one_percentage_among_amounts_marks_its_row():
    rows = [["Sales", "900"], ["Cost", "300"], ["Margin", "66%"]]
    assert normalize_number_column(rows, 1, "2026") == []
    assert rows[-1] == ["Margin (%)", "66"]


def test_a_misread_separator_is_repaired_and_named():
    rows = _column("91.653.20", "1,200.00", "3,400.00", "5,600.00")
    assert repair_separators(rows, 0, "amount") == [
        'amount: read "91.653.20" as "91,653.20", like the rest.'
    ]
    assert rows[0] == ["91,653.20"]


@pytest.mark.parametrize("value", ["100-250.00", "10.0.0.12"])
def test_a_range_or_an_address_is_not_repaired(value):
    rows = _column(value, "1,200.00", "3,400.00", "5,600.00")
    repair_separators(rows, 0, "amount")
    assert rows[0] == [value]


def test_symbols_on_scans():
    rows = _column("S1,200", "$300", "$400", "5900")
    [doubt] = repair_symbols(rows, 0, "amount")
    assert rows[0] == ["$1,200"]
    assert '"5900"' in doubt and "currency sign" in doubt


def _pages(first, second):
    return join_pages([_grid(first, page=1), _grid(second, page=2)])


def test_a_table_goes_on_with_and_without_its_header():
    header, rent, power = ["Item", "2026"], ["Rent", "100"], ["Power", "30"]
    for second in ([header, power], [power]):
        [table] = _pages([header, rent], second)
        assert (table.pages, table.rows) == ([1, 2], [rent, power])


def test_another_header_is_another_table():
    first, second = (
        [["Item", "2026"], ["Rent", "1"]],
        [["Shop", "Sales"], ["Pune", "2"]],
    )
    assert [table.pages for table in _pages(first, second)] == [[1], [2]]


def test_a_row_cut_by_the_end_of_the_page_is_one_row():
    first = [["Item", "Note", "2026"], ["Rent", "paid in", "100"]]
    second = [["", "two parts", ""], ["Power", "", "30"]]
    [table] = join_pages([_grid(first), _grid(second, 2, continues_previous_page=True)])
    assert table.rows == [["Rent", "paid in two parts", "100"], ["Power", "", "30"]]


def test_names_and_descriptions_of_tables():
    grid = _grid([["Item", "2026"], ["Rent", "100"]], 3, title="Balance sheet")
    grid.amount_unit = "₹ in lakhs"
    [table] = join_pages([grid])
    assert name_table(table, "Report 2026.pdf", True, []) == "report_2026"
    assert name_table(table, "Report 2026.pdf", False, []) == "balance_sheet"
    taken = ["balance_sheet", "balance_sheet_2"]
    assert name_table(table, "Report.pdf", False, taken) == "balance_sheet_3"
    assert describe_table(table, "Report.pdf") == (
        "Balance sheet. From Report.pdf, page 3. Amounts: ₹ in lakhs."
    )
