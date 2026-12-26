"""What the commands share: the metastore, and errors as exit codes."""

from collections.abc import Iterator
from contextlib import contextmanager

import typer
from pydantic import ValidationError

from datalyst.bootstrap import open_ready_metastore
from datalyst.config import get_boot_settings
from datalyst.core.exceptions import ConfigurationError, DatalystError
from datalyst.core.invalid_values import reason
from datalyst.metastore import Metastore


@contextmanager
def ready_metastore() -> Iterator[Metastore]:
    """The metastore for as long as a command runs, with errors as exit codes."""
    with (
        errors_as_exit_codes(),
        open_ready_metastore(get_boot_settings()) as metastore,
    ):
        yield metastore


@contextmanager
def errors_as_exit_codes() -> Iterator[None]:
    """2 when the installation is set up wrongly, 1 for other expected errors."""
    try:
        yield
    except ValidationError as e:
        typer.echo(f"Invalid configuration: {_problems(e)}", err=True)
        raise typer.Exit(2) from e
    except ConfigurationError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(2) from e
    except DatalystError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(1) from e


def _problems(error: ValidationError) -> str:
    """Only the start-up options are checked here; the others have an error that
    names them."""
    return "; ".join(
        f"DATALYST_{str(problem['loc'][0]).upper()}: {reason(problem)}"
        if problem["loc"]
        else reason(problem)
        for problem in error.errors()
    )
