"""What Datalyst knows about a data source: its tables and columns, how they are
linked, and the business terms. Admins can correct all of it here."""

from ui.views.catalog.describing import start_describing
from ui.views.catalog.page import render
from ui.views.catalog.source_text import describe_label

__all__ = ["describe_label", "render", "start_describing"]
