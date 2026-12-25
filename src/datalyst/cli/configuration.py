"""The commands under ``datalyst config``."""

from typing import Annotated, Any

import typer

from datalyst.cli.process import ready_metastore
from datalyst.config import (
    OPTIONS_BY_NAME,
    SECTIONS,
    get_boot_settings,
    option,
    options_markdown,
    plain_value,
)
from datalyst.services import ConfigService

config_app = typer.Typer(help="Show the effective configuration.", no_args_is_help=True)


@config_app.command(
    "list",
    help="Print the effective configuration. Secrets are hidden.",
)
def list_values(
    section: Annotated[str | None, typer.Option(help="Only this section.")] = None,
    include_sources: Annotated[
        bool, typer.Option(help="Show where each value comes from.")
    ] = False,
    include_descriptions: Annotated[
        bool, typer.Option(help="Describe each option.")
    ] = False,
    env: Annotated[
        bool,
        typer.Option("--env", help="Print changed options as environment variables."),
    ] = False,
) -> None:
    boot = get_boot_settings()
    with ready_metastore() as metastore:
        text = ConfigService(metastore).export(
            "env" if env else "ini",
            section=section,
            include_sources=include_sources,
            include_descriptions=include_descriptions,
            boot=boot,
        )
    typer.echo(text, nl=False)


@config_app.command("get-value", help="Print one option's effective value.")
def print_value(
    section: Annotated[str, typer.Argument(help=f"One of: {', '.join(SECTIONS)}.")],
    key: Annotated[str, typer.Argument(help="Option name within the section.")],
) -> None:
    with ready_metastore() as metastore:
        chosen = option(f"{section}.{key}")
        if chosen.secret:
            typer.echo("Secret values are not printed.", err=True)
            raise typer.Exit(1)
        value = plain_value(ConfigService(metastore).current(), chosen)
    typer.echo(_as_text(value))


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value).lower()
    return str(value)


@config_app.command("options", help="List every option with its environment variable.")
def list_options(
    markdown: Annotated[
        bool, typer.Option("--markdown", help="As the tables in docs/settings.md.")
    ] = False,
) -> None:
    if markdown:
        typer.echo(options_markdown(), nl=False)
        return
    for each in OPTIONS_BY_NAME.values():
        typer.echo(f"{each.name:34} {each.env_var:44} {each.description}")
