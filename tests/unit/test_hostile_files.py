"""Files made to do harm: whatever is in them is data, never something to run."""

import gzip
import json
import os
import random
import subprocess
import sys
import zipfile
from pathlib import Path

import duckdb
import openpyxl
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from datalyst.connectors.files import worker
from datalyst.connectors.files.excel import workbook as excel_workbook
from datalyst.connectors.files.importer import import_file
from datalyst.connectors.files.reading_database import reading_db
from datalyst.core import isolated
from datalyst.core.exceptions import ConfigurationError

SECRET = "the-key-of-this-server"


@pytest.fixture
def out(tmp_path) -> Path:
    return tmp_path / "out"


def rows(out: Path, table: str) -> list[tuple]:
    return duckdb.sql(f"FROM read_parquet('{out / table}.parquet')").fetchall()


def workbook(path: Path, **parts: str) -> Path:
    """A real workbook, with some of its parts replaced."""
    book = openpyxl.Workbook()
    book.active.append(["name", "amount"])
    book.active.append(["a", 1])
    book.save(path)
    with zipfile.ZipFile(path) as z:
        content = {n: z.read(n) for n in z.namelist()}
    for name, text in parts.items():
        content[{"sheet": "xl/worksheets/sheet1.xml"}.get(name, name)] = text.encode()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in content.items():
            z.writestr(name, data)
    return path


SHEET = (
    '<?xml version="1.0"?>{doctype}<worksheet '
    'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
    '<row r="1"><c r="A1" t="inlineStr"><is><t>name</t></is></c></row>'
    '<row r="2"><c r="A2" t="inlineStr"><is><t>{value}</t></is></c></row>'
    "</sheetData></worksheet>"
)


def test_what_reads_a_file_gets_no_keys(monkeypatch):
    for name in (
        "DATALYST_SECRET_KEY", "DATALYST_METASTORE_URL", "AWS_SECRET_ACCESS_KEY",
        "GEMINI_API_KEY", "PGPASSWORD", "MY_OWN_THING", "AWS_PROFILE",
    ):  # fmt: skip
        monkeypatch.setenv(name, SECRET)
    given = isolated.harmless_environment()
    assert SECRET not in given.values()
    assert given["PATH"]


def test_a_workbook_cannot_read_files_of_the_server(tmp_path, out):
    private = tmp_path / "private.txt"
    private.write_text(SECRET)
    evil = workbook(
        tmp_path / "x.xlsx",
        sheet=SHEET.format(
            doctype=f'<!DOCTYPE w [<!ENTITY e SYSTEM "file://{private}">]>', value="&e;"
        ),
    )
    with pytest.raises(ConfigurationError) as e:
        worker.read_file(evil, "x.xlsx", out)
    assert SECRET not in str(e.value)
    assert not list(out.glob("*"))


def test_a_workbook_that_multiplies_itself_is_refused(tmp_path, out):
    entities = '<!ENTITY a0 "aaaaaaaaaa">' + "".join(
        f'<!ENTITY a{i} "{f"&a{i - 1};" * 10}">' for i in range(1, 10)
    )
    evil = workbook(
        tmp_path / "x.xlsx",
        sheet=SHEET.format(doctype=f"<!DOCTYPE w [{entities}]>", value="&a9;"),
    )
    with pytest.raises(ConfigurationError):
        worker.read_file(evil, "x.xlsx", out)


def test_a_workbook_that_unpacks_too_large_is_refused(tmp_path, out, monkeypatch):
    monkeypatch.setattr(excel_workbook, "MAX_UNPACKED_BYTES", 1000)
    with pytest.raises(ConfigurationError, match="unpacks to about"):
        import_file(workbook(tmp_path / "x.xlsx"), "x.xlsx", out)


def test_macros_formulas_and_commands_stay_text(tmp_path, out):
    marker = tmp_path / "ran"
    values = [
        f"=cmd|'/c touch {marker}'!A1",
        f"$(touch {marker})",
        f"`touch {marker}`; touch {marker}",
        f"'); COPY (SELECT 1) TO '{marker}'; --",
        "__import__('os').system('id')",
        "{{7*7}}",
    ]
    csv = tmp_path / "x.csv"
    csv.write_text(
        "note,n\n" + "".join(f'"{v}",{i}\n' for i, v in enumerate(values, 1))
    )
    worker.read_file(csv, "x.csv", out)
    assert [r[0] for r in rows(out, "x")] == values

    workbook(tmp_path / "m.xlsm", **{"xl/vbaProject.bin": f"touch {marker}"})
    worker.read_file(tmp_path / "m.xlsm", "m.xlsm", out)
    assert rows(out, "m") == [("a", 1)]
    assert not marker.exists()


@pytest.mark.parametrize(
    "name",
    [
        "../../outside.csv", "/etc/passwd.csv", "a'; DROP TABLE x; --.csv",
        "$(touch ran).csv", "*.csv", "..csv", "x\n.csv", "--help.csv",
    ],
)  # fmt: skip
def test_names_cannot_lead_out_of_the_folder(tmp_path, out, name):
    source = tmp_path / "upload"
    source.write_text("a,b\n1,2\n")
    before = {p for p in tmp_path.rglob("*")}
    (table,) = worker.read_file(source, name, out)
    new = {p for p in tmp_path.rglob("*")} - before
    assert new == {out, out / f"{table.name}.parquet"}
    assert (out / f"{table.name}.parquet").resolve().parent == out.resolve()


def test_headings_are_not_run_as_sql(tmp_path, out):
    marker = tmp_path / "ran"
    evil = f"a\" FROM (SELECT 1)) TO '{marker}'; --"
    source = tmp_path / "x.parquet"
    pq.write_table(pa.table({evil: [1], "b'); DROP": ["2"]}), source)
    worker.read_file(source, "x.parquet", out)
    assert rows(out, "x") == [(1, "2")]
    assert not marker.exists()


def test_the_reading_database_sees_only_its_folders(tmp_path):
    (tmp_path / "mine").mkdir()
    (tmp_path / "private.csv").write_text("a\n1\n")
    db = reading_db(tmp_path / "mine")
    for sql in (
        f"FROM read_csv('{tmp_path}/private.csv')",
        f"FROM read_text('{tmp_path}/mine/../private.csv')",
        "FROM read_csv('http://127.0.0.1:9/x.csv')",
        f"COPY (SELECT 1) TO '{tmp_path}/new.csv'",
        f"ATTACH '{tmp_path}/new.db'",
        "INSTALL httpfs",
        "SET enable_external_access = true",
        f"SET allowed_directories = ['{tmp_path}']",
    ):
        with pytest.raises(duckdb.Error):
            db.execute(sql).fetchall()
    assert not list(tmp_path.glob("new*"))


def test_damaged_files_only_give_a_message(tmp_path, out):
    """Real files with random bytes changed, as someone looking for a mistake in the
    libraries would try."""
    book = workbook(tmp_path / "a.xlsx").read_bytes()
    pq.write_table(pa.table({"a": list(range(50)), "b": ["x"] * 50}), tmp_path / "a.pq")
    parquet = (tmp_path / "a.pq").read_bytes()
    text = gzip.compress(b"a,b\n" + b"1,2\n" * 50)
    chance = random.Random(4)
    for i in range(12):
        for suffix, good in ((".xlsx", book), (".parquet", parquet), (".csv.gz", text)):
            bad = bytearray(good)
            for _ in range(chance.choice((1, 5, 40))):
                bad[chance.randrange(4, len(bad) - 4)] = chance.randrange(256)
            source = tmp_path / f"bad{suffix}"
            source.write_bytes(bad)
            try:
                worker.read_file(source, f"bad{i}{suffix}", out)
            except ConfigurationError as e:
                assert "Traceback" not in str(e)
                assert str(tmp_path) not in str(e)
    assert not list(out.glob(".*"))


def test_a_reader_that_dies_or_hangs_leaves_the_server_running(
    tmp_path, out, monkeypatch, caplog
):
    source = tmp_path / "x.csv"
    source.write_text("a\n1\n")
    with monkeypatch.context() as m:
        ending = tmp_path / "python"
        ending.write_text("#!/bin/sh\nkill -ABRT $$\n")
        ending.chmod(0o755)
        m.setattr(isolated.sys, "executable", str(ending))
        with pytest.raises(ConfigurationError, match="could not be read"):
            worker.read_file(source, "x.csv", out)
    monkeypatch.setattr(worker, "SECONDS", 0.01)
    with pytest.raises(ConfigurationError, match="too long"):
        worker.read_file(source, "x.csv", out)


@pytest.mark.skipif(sys.platform != "linux", reason="only Linux has /proc")
def test_the_keys_cannot_be_looked_up_from_outside():
    code = (
        "import subprocess, sys, os\n"
        "from datalyst.core import isolated\n"
        "isolated.protect_server()\n"
        "look = f'print(open(\"/proc/{os.getpid()}/environ\").read())'\n"
        "print(subprocess.run([sys.executable, '-c', look], capture_output=True, "
        "text=True, env={}))"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        env={**os.environ, "DATALYST_SECRET_KEY": SECRET},
        capture_output=True,
        text=True,
    )
    if os.geteuid() != 0:  # root may look anywhere
        assert SECRET not in done.stdout
        assert "PermissionError" in done.stdout


def test_what_the_reader_answers_is_only_data(tmp_path, out):
    source = tmp_path / "x.csv"
    source.write_text("a\n1\n")
    (table,) = worker.read_file(source, "x.csv", out)
    assert json.dumps(table.columns) == '["a"]'
