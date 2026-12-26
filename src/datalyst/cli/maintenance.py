"""The commands for whoever operates the installation."""

import getpass
from typing import Annotated

import typer

from datalyst.bootstrap import open_metastore
from datalyst.cli.process import errors_as_exit_codes, ready_metastore
from datalyst.config import get_boot_settings
from datalyst.security import hash_password
from datalyst.security.secrets import KEY_VARIABLE


def migrate() -> None:
    with errors_as_exit_codes(), open_metastore(get_boot_settings()) as metastore:
        applied = metastore.migrate()
    if applied:
        typer.echo(f"Applied migrations: {', '.join(applied)}")
    else:
        typer.echo("Metastore is up to date.")
    if metastore.reencrypted:
        typer.echo(
            f"Encrypted the connections of {metastore.reencrypted} data sources."
        )
    if not metastore.secrets.enabled:
        typer.echo(
            f"Warning: {KEY_VARIABLE} is not set, so database passwords and keys are "
            "stored unencrypted. See docs/deployment.md (Secrets).",
            err=True,
        )


def reset_password(
    email: Annotated[str, typer.Argument(help="The user's email.")],
) -> None:
    with ready_metastore() as metastore:
        user = metastore.users.get_by_email(email)
        password = getpass.getpass("New password (10+ characters): ")
        if password != getpass.getpass("Again: "):
            typer.echo("The passwords do not match.", err=True)
            raise typer.Exit(1)
        metastore.users.set_password(user.id, hash_password(password))
        metastore.audit.add("the command line", "Set a new password", user.email)
    typer.echo(f"Password changed for {user.email}.")
    if not user.active:
        typer.echo("They are blocked: an admin has to unblock them under People.")
