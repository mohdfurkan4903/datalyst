"""Commands for running and operating a Datalyst installation.

Everything people do day to day (connecting databases, asking questions, managing
users and settings) happens in the web UI. The CLI only starts the services and
covers tasks an operator needs without the UI.
"""

import typer
from dotenv import load_dotenv

from datalyst.cli.configuration import config_app
from datalyst.cli.maintenance import migrate, reset_password
from datalyst.cli.services import api, mcp, worker
from datalyst.cli.version import common_options

__all__ = ["app", "config_app", "main"]

app = typer.Typer(
    help="Datalyst: an AI data analyst for your databases. "
    "Run the services here; everything else happens in the web UI.",
    no_args_is_help=True,
)


app.callback()(common_options)
app.command(help="Create or upgrade the metastore tables.")(migrate)
app.command(help="Run the HTTP API.")(api)
app.command(help="Run the background sync worker until stopped.")(worker)
app.command(
    help="Serve MCP over stdin/stdout for a local AI tool (Claude Desktop, Cursor...). "
    "Reads the metastore like the API does and acts for the owner of the access "
    "token in DATALYST_ACCESS_TOKEN. Remote tools should use the API's /mcp URL."
)(mcp)
app.command(
    "reset-password",
    help="Set a user's password when nobody can sign in; ends their sessions.",
)(reset_password)
app.add_typer(config_app, name="config")


def main() -> None:
    """The ``datalyst`` command. ``.env`` in the current folder counts as
    environment variables, so the secret key and pinned options work there too;
    variables that are already set win."""
    load_dotenv(".env")
    app()
