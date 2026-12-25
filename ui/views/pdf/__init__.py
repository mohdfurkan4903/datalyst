"""The window that shows the tables found in a PDF next to its pages. Only what is
approved here is added: a misread number would give a wrong answer later."""

from ui.views.pdf.file_names import is_pdf, shown_name
from ui.views.pdf.review_state import start, waiting
from ui.views.pdf.window import review

__all__ = ["is_pdf", "review", "shown_name", "start", "waiting"]
