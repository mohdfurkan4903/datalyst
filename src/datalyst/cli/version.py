from typing import Annotated

import typer

import datalyst


def show_version(is_asked: bool) -> None:
    if is_asked:
        typer.echo(f"datalyst {datalyst.__version__}")
        raise typer.Exit


def common_options(
    version: Annotated[
        bool,
        typer.Option(
            "--version", help="Show the version.", callback=show_version, is_eager=True
        ),
    ] = False,
) -> None:
    pass  # typer needs it for an option that comes before the command
