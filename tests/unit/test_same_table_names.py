"""Files with tables of the same name: each keeps its own."""

import json

import pytest
from openpyxl import Workbook

from datalyst.connectors.files import FilesDataSource, FileStore
from datalyst.connectors.files.table_origins import ORIGINS_FILE
from ui.views.sources.uploaded_files import _what_was_done


@pytest.fixture
def store(tmp_path):
    return FileStore.create(tmp_path / "files")


@pytest.fixture
def add(tmp_path, store):
    def add_file(filename, content):
        path = tmp_path / "incoming"
        path.write_bytes(content)
        return store.add(path, filename)

    return add_file


@pytest.fixture
def add_workbook(tmp_path, store):
    def add_file(filename, **sheets):
        workbook = Workbook()
        workbook.remove(workbook.active)
        for title, value in sheets.items():
            sheet = workbook.create_sheet(title)
            sheet.append(["n"])
            sheet.append([value])
        workbook.save(tmp_path / "incoming.xlsx")
        return store.add(tmp_path / "incoming.xlsx", filename)

    return add_file


def pdf_tables(name, value):
    table = {"name": name, "columns": ["n"], "rows": [[str(value)]]}
    return json.dumps({"tables": [table]}).encode()


def values(store):
    with FilesDataSource(store.url, store.directory.parent) as source:
        return {
            file.table: source.execute(f"SELECT n FROM {file.table}").rows[0][0]
            for file in store.files()
        }


def test_a_workbook_keeps_the_sheets_of_another(store, add_workbook):
    add_workbook("Budget 2023.xlsx", Data=2023, Notes=1)
    added = add_workbook("Budget 2024.xlsx", Data=2024, Plan=2)
    assert values(store) == {
        "data": 2023,
        "notes": 1,
        "budget_2024_data": 2024,
        "plan": 2,
    }
    assert not any(table.replaced for table in added)
    [note] = added[0].notes
    assert note == (
        "Several files have a table 'data'. The one from 'Budget 2024.xlsx' is "
        "'budget_2024_data'."
    )


def test_a_newer_workbook_replaces_its_own_sheets(store, add_workbook):
    add_workbook("Budget 2023.xlsx", Data=2023, Notes=1)
    add_workbook("Budget 2024.xlsx", Data=2024, Plan=2)
    newer = add_workbook("budget 2024.XLSX", Data=2025, Plan=3)
    assert all(table.replaced and not table.notes for table in newer)
    add_workbook("Budget 2023.xlsx", Data=2020, Notes=4)
    assert values(store) == {
        "data": 2020,
        "notes": 4,
        "budget_2024_data": 2025,
        "plan": 3,
    }


def test_a_workbook_keeps_the_table_of_a_csv_file(store, add, add_workbook):
    add("clean.csv", b"n\n1\n")
    add_workbook("book.xlsx", Clean=2, Other=3)
    assert values(store) == {"clean": 1, "book_clean": 2, "other": 3}


def test_a_csv_file_keeps_the_sheet_of_a_workbook(store, add, add_workbook):
    add_workbook("book.xlsx", Clean=2, Other=3)
    add("clean.csv", b"n\n1\n")
    assert values(store) == {"clean": 2, "clean_2": 1, "other": 3}


def test_a_pdf_keeps_the_table_of_another_with_the_same_heading(store, add):
    add("May.pdf.json", pdf_tables("Sales", 5))
    [june] = add("June.pdf.json", pdf_tables("Sales", 6))
    assert "'June.pdf' is 'june_sales'" in june.notes[0]
    add("June.pdf.json", pdf_tables("Sales", 7))
    assert values(store) == {"sales": 5, "june_sales": 7}


def test_the_same_file_in_another_format_is_a_newer_version(store, add, add_workbook):
    add("sales.csv", b"n\n1\n")
    [table] = add_workbook("Sales.xlsx", Sheet1=2)
    assert table.replaced
    assert values(store) == {"sales": 2}


def test_a_removed_table_leaves_its_name_free(store, add_workbook):
    add_workbook("a.xlsx", Data=1, Notes=1)
    store.remove("data")
    add_workbook("b.xlsx", Data=2, Plan=2)
    add_workbook("a.xlsx", Data=3, Notes=3)
    assert values(store) == {"data": 2, "a_data": 3, "notes": 3, "plan": 2}


def test_tables_added_before_their_files_were_remembered(store, add, add_workbook):
    add("sales.csv", b"n\n1\n")
    add_workbook("old.xlsx", Data=1, Notes=1)
    (store.directory / ORIGINS_FILE).unlink()
    [sales] = add("sales.csv", b"n\n2\n")
    assert sales.replaced
    # Which workbook the sheets came from can't be known, so they are kept.
    add_workbook("old.xlsx", Data=2, Notes=2)
    assert values(store) == {
        "data": 1,
        "notes": 1,
        "old_data": 2,
        "old_notes": 2,
        "sales": 2,
    }


def test_long_names_stay_apart(store, add_workbook):
    title = "a" * 31
    for number in range(3):
        add_workbook(f"{'b' * 60} {number}.xlsx", **{title: number, "x": number})
    names = [file.table for file in store.files()]
    assert len(names) == 6
    assert all(len(name) <= 63 for name in names)


def test_the_page_says_when_a_table_was_updated():
    new, updated = {"table": "a", "replaced": False}, {"table": "b", "replaced": True}
    assert _what_was_done([new], "File added") == "File added"
    assert _what_was_done([new, updated], "File added") == "Updated b"
