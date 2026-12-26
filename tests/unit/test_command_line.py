"""Mistakes at the start of a command are one clear line."""

import pytest
from typer.testing import CliRunner

import datalyst
from datalyst.cli import app
from datalyst.config import get_boot_settings

GOOD = "postgresql://a:b@127.0.0.1:1/x"


@pytest.fixture
def run(monkeypatch):
    def run(*arguments, **variables):
        monkeypatch.setenv("DATALYST_METASTORE_URL", GOOD)
        for name, value in variables.items():
            monkeypatch.setenv(name, value)
        get_boot_settings.cache_clear()
        return CliRunner().invoke(app, arguments)

    yield run
    get_boot_settings.cache_clear()


@pytest.mark.parametrize(
    "address", ["postgres//admin:S3cretPw@db/x", "mysql://a:S3cretPw@h/db"]
)
def test_a_mistyped_address_does_not_show_its_password(run, address):
    result = run("migrate", DATALYST_METASTORE_URL=address)
    assert result.exit_code == 2
    assert "S3cretPw" not in result.output
    assert "postgresql://user:password@host" in result.output


@pytest.mark.parametrize(
    ("name", "value", "text"),
    [
        ("DATALYST_METASTORE_POOL_MAX_SIZE", "abc", "MAX_SIZE: must be a whole number"),
        ("DATALYST_METASTORE_POOL_MIN_SIZE", "20", "larger than"),
    ],
)
def test_wrong_start_up_options_are_named(run, name, value, text):
    result = run("migrate", **{name: value})
    assert result.exit_code == 2 and text in result.output
    assert "pydantic" not in result.output


@pytest.mark.parametrize("option", [("--port", "99999"), ("--workers", "0")])
def test_impossible_numbers_are_refused(run, option):
    assert run("api", *option).exit_code == 2


def test_the_version_can_be_asked_for(run):
    assert run("--version").output.strip() == f"datalyst {datalyst.__version__}"
