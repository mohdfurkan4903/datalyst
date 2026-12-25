"""Fetches spreadsheets from Google as Excel files, which keep numbers and dates
as such.

A sheet shared with "anyone with the link" is fetched the way a browser does. A
private one is fetched through the Drive API by a service account that the sheet
was shared with. Only addresses made here, at Google, are ever opened."""

from datalyst.connectors.sheets.links import parse_link
from datalyst.connectors.sheets.service_account import service_account_email
from datalyst.connectors.sheets.store import SheetsStore

__all__ = ["SheetsStore", "parse_link", "service_account_email"]
