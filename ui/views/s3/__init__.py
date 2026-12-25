"""A bucket on S3 or similar storage as a data source: the form to add one, and what
was found in it."""

from ui.views.s3.add_bucket import add_form
from ui.views.s3.bucket_panel import KIND, panel

__all__ = ["KIND", "add_form", "panel"]
