"""What a page needs to know about the person who uses the app, and how it asks the
server for something."""

from ui.session.background import in_background
from ui.session.calls import attempt, call, last_known, needed, out_of_reach, succeeded
from ui.session.cookies import SESSION_COOKIE, sync_cookie
from ui.session.features import (
    learns_from_chats,
    may_upload,
    memory_in_use,
    natural_voice_ready,
    upload_limit_mb,
    voice_ready,
)
from ui.session.forms import as_first_shown, clear_form, form_key
from ui.session.names import people_by_label, source_label, user_names
from ui.session.page_links import go_to_page, page_link
from ui.session.person import current_user, is_admin, signed_in
from ui.session.server import API_URL, client
from ui.session.signing_in import (
    end_session,
    needs_setup,
    restore_session,
    set_up,
    sign_in,
    sign_out,
)
from ui.session.source_picker import AUTO, last_picked, pick_source

__all__ = [
    "API_URL",
    "AUTO",
    "SESSION_COOKIE",
    "as_first_shown",
    "attempt",
    "call",
    "clear_form",
    "client",
    "current_user",
    "end_session",
    "form_key",
    "go_to_page",
    "in_background",
    "is_admin",
    "last_known",
    "last_picked",
    "learns_from_chats",
    "may_upload",
    "memory_in_use",
    "natural_voice_ready",
    "needed",
    "needs_setup",
    "out_of_reach",
    "page_link",
    "people_by_label",
    "pick_source",
    "restore_session",
    "set_up",
    "sign_in",
    "sign_out",
    "signed_in",
    "source_label",
    "succeeded",
    "sync_cookie",
    "upload_limit_mb",
    "user_names",
    "voice_ready",
]
