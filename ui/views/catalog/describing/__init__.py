"""An admin says what the data means, the AI model sorts it into descriptions,
business terms and links, and the admin checks them before anything is saved."""

from ui.views.catalog.describing.draft import described_source, start_describing
from ui.views.catalog.describing.page import show_describing

__all__ = ["described_source", "show_describing", "start_describing"]
