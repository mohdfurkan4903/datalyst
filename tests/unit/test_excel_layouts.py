"""Sheets made for people: merged cells, several tables, no titles."""

from datetime import date

import pytest
from openpyxl import Workbook

from datalyst.connectors.files import FilesDataSource, FileStore


@pytest.fixture
def store(tmp_path):
    return FileStore.create(tmp_path / "files")


@pytest.fixture
def add(tmp_path, store):
    def add_sheet(rows, merged=(), sheets=()):
        workbook = Workbook()
        for row in rows:
            workbook.active.append(row)
        for cells in merged:
            workbook.active.merge_cells(cells)
        for title in sheets:
            workbook.create_sheet(title).append(["id", "name"])
            workbook[title].append([1, "Ann"])
        path = tmp_path / "book.xlsx"
        workbook.save(path)
        return store.add(path, "Sales.xlsx")

    return add_sheet


def read(store, query):
    with FilesDataSource(store.url, store.directory.parent) as source:
        return source.execute(query).rows


NORTH_AND_SOUTH = [
    ["Region", "Product", "Amount"],
    ["North", "Tea", 10],
    [None, "Coffee", 20],
    ["South", "Tea", 30],
    [None, "Coffee", 40],
]


def test_merged_cells_count_for_every_row(add, store):
    [table] = add(NORTH_AND_SOUTH, merged=["A2:A3", "A4:A5"])
    assert read(
        store, "SELECT region, sum(amount) FROM sales GROUP BY 1 ORDER BY 1"
    ) == [
        ["North", 30],
        ["South", 70],
    ]
    assert table.notes == [
        "Merged cells: each row they cover has their value (region)."
    ]


def test_an_empty_cell_that_is_not_merged_stays_empty(add, store):
    [table] = add(NORTH_AND_SOUTH, merged=["A2:A3"])
    assert read(store, "SELECT count(*) FROM sales WHERE region IS NULL") == [[1]]
    assert table.rows == 4


def test_a_merged_number_is_noted_as_it_is_summed_again(add):
    rows = [["Order", "Item", "Total"], [1, "Tea", 50], [None, "Milk", None]]
    [table] = add(rows, merged=["A2:A3", "C2:C3"])
    assert table.notes[0].endswith("A sum of order, total counts it once for each row.")


def test_merged_cells_over_empty_rows_make_no_rows(add):
    rows = [["Region", "Amount"], ["North", 10], [None, None], ["South", 5]]
    [table] = add(rows, merged=["A2:A3"])
    assert (table.rows, table.notes) == (2, [])


@pytest.mark.parametrize("years", [(2025, 2026), ("2025", "2026")])
@pytest.mark.parametrize("above", [[], [["Sales report"], []]])
def test_titles_on_two_lines_become_one(add, store, years, above):
    first = len(above) + 1
    rows = [
        *above,
        ["Region", years[0], None, years[1], None],
        [None, "Q1", "Q2", "Q1", "Q2"],
        ["North", 1, 2, 3, 4],
        ["South", 5, 6, 7, 8],
    ]
    merged = [f"A{first}:A{first + 1}", f"B{first}:C{first}", f"D{first}:E{first}"]
    [table] = add(rows, merged)
    quarters = ["c_2025_q1", "c_2025_q2", "c_2026_q1", "c_2026_q2"]
    assert table.columns == ["region", *quarters]
    assert read(store, "SELECT sum(c_2026_q2) FROM sales") == [[12]]


def test_years_below_a_merged_title_are_titles(add):
    rows = [["Region", "Shop", "Sales", None], [None, None, 2024, 2025]]
    rows += [["North", "A", 10, 20], ["South", "B", 30, 40]]
    [table] = add(rows, merged=["A1:A2", "B1:B2", "C1:D1"])
    assert table.columns == ["region", "shop", "sales_2024", "sales_2025"]
    assert table.rows == 2


def test_a_title_merged_for_looks_takes_no_row(add):
    rows = [["Name", None, "City", "Age"], ["Ann", "Lee", "Oslo", 30]]
    [table] = add(rows, merged=["A1:B1"])
    assert table.columns == ["name", "column_2", "city", "age"]


def test_a_heading_merged_over_the_table_is_skipped(add):
    rows = [["Sales 2024", None, None, "Draft"], ["Region", "Tea", "Milk", "Total"]]
    [table] = add([*rows, ["North", 1, 2, 3]], merged=["A1:C1"])
    assert table.columns == ["region", "tea", "milk", "total"]


TWO_COLUMNS = [["Region", "Amount"], ["North", 10], ["South", 20]]
FOUR_COLUMNS = [
    ["Order", "Customer", "Placed", "Total"],
    [1, "Ann", date(2024, 1, 5), 7.5],
    [2, "Bob", date(2024, 1, 6), 2.5],
]


@pytest.mark.parametrize("heading", [[], [["Orders of January"]]])
def test_a_table_below_another_is_its_own(add, store, heading):
    tables = add([*FOUR_COLUMNS, [], *heading, *TWO_COLUMNS])
    assert [(table.name, table.rows) for table in tables] == [
        ("sales", 2),
        ("sales_2", 2),
    ]
    assert tables[0].notes == ["The sheet 'Sheet' has 2 tables."]
    assert tables[0].columns == ["order", "customer", "placed", "total"]
    assert read(store, "SELECT sum(total) FROM sales") == [[10.0]]
    assert read(store, "SELECT sum(amount) FROM sales_2") == [[30]]


def test_the_main_table_keeps_its_name_when_a_small_one_is_added_above(add, store):
    add(FOUR_COLUMNS)
    tables = add([*TWO_COLUMNS, [], *FOUR_COLUMNS])
    assert [(table.name, table.replaced) for table in tables] == [
        ("sales", True),
        ("sales_2", False),
    ]
    assert read(store, "SELECT sum(total) FROM sales") == [[10.0]]


def test_tables_of_the_same_width_are_not_run_together(add, store):
    costs = [["Item", "Cost"], ["Rent", 5], ["Power", 6]]
    tables = add([*TWO_COLUMNS, [], *costs], sheets=["People"])
    assert [table.name for table in tables] == ["sheet", "sheet_2", "people"]
    assert read(store, "SELECT sum(cost) FROM sheet_2") == [[11]]


def test_a_table_below_titles_on_two_lines(add, store):
    rows = [
        ["Region", "2025", None],
        [None, "Q1", "Q2"],
        ["North", 1, 2],
        [None, "n/a", 4],
        ["South", 5, 6],
        [],
        ["Costs"],
        ["Item", "Cost"],
        ["Rent", 7],
        ["Power", 8],
    ]
    tables = add(rows, merged=["A1:A2", "B1:C1", "A3:A4"])
    assert [table.columns for table in tables] == [
        ["region", "c_2025_q1", "c_2025_q2"],
        ["item", "cost"],
    ]
    assert read(store, "SELECT region, c_2025_q2 FROM sales") == [
        ["North", 2],
        ["North", 4],
        ["South", 6],
    ]


def test_an_empty_row_does_not_end_a_table(add, store):
    more = [["West", 30], [], ["East", "n/a"], ["Mid", 40], [], ["Sum", 100]]
    [table] = add([*TWO_COLUMNS, [], *more])
    assert (table.name, table.rows) == ("sales", 6)


def test_lines_about_the_file_are_no_table_and_noted(add):
    about = [["Made by", "Ann"], ["Team", "Sales"], ["Pages", "3"]]
    [table] = add([*about, [], *FOUR_COLUMNS])
    assert (table.name, table.rows) == ("sales", 2)
    assert table.notes == ["Left out as lines above the table: rows 1 to 3."]


def test_a_sheet_without_titles_keeps_its_first_row(add, store):
    [table] = add([["Ann", 10, 2.5], ["Bob", 20, 3.5], ["Cem", 30, 4.5]])
    assert (table.columns, table.rows) == (["column_1", "column_2", "column_3"], 3)
    assert "numbered" in table.notes[0]
    assert read(store, "SELECT sum(column_2) FROM sales") == [[60]]


@pytest.mark.parametrize(
    "titles",
    [
        ["Region", 2023, 2024, 2025],
        ["Region", 1, 2, 3],
        ["Region", date(2024, 1, 1), date(2024, 2, 1), date(2024, 3, 1)],
    ],
)
def test_years_numbers_and_months_can_be_titles(add, titles):
    [table] = add([titles, ["North", 10, 20, 30], ["South", 40, 50, 60]])
    assert table.rows == 2 and table.columns[0] == "region"
