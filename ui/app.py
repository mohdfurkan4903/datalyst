import sys
from pathlib import Path

from streamlit import runtime

if not runtime.exists():
    sys.exit("Start the web UI with: streamlit run ui/app.py")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ui.client import ApiError
from ui.entry_pages import choose_entry_page, unavailable_page
from ui.navigation import show_signed_in, show_signed_out
from ui.session import restore_session, signed_in, sync_cookie

entry_page = None
try:
    restore_session()
    if not signed_in():
        entry_page = choose_entry_page()
except ApiError as error:
    entry_page = unavailable_page(error)
sync_cookie()
if signed_in():
    show_signed_in()
else:
    show_signed_out(entry_page)
