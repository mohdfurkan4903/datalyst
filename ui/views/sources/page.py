from ui.design import back, page_title
from ui.session import client, is_admin, may_upload, needed, source_label
from ui.views.sources.about_source import about_source, can_manage
from ui.views.sources.add_data import show_add_data
from ui.views.sources.describe_offer import show_describe_offer
from ui.views.sources.manage_source import manage_as_admin, manage_as_owner
from ui.views.sources.navigation import ADD_DATA, open_list, opened_view
from ui.views.sources.source_list import show_list
from ui.views.sources.upload_notes import show_upload_notes


def render() -> None:
    """The list of sources, or one of them, or the form to add one."""
    sources = needed(client().sources.all)
    view = opened_view()
    show_upload_notes()
    show_describe_offer(sources)
    if view == ADD_DATA and may_upload():
        back("All data", open_list)
        page_title("Add data")
        show_add_data()
        return
    for source in sources:
        if source["id"] == view and can_manage(source):
            _show_source(source)
            return
    show_list(sources)


def _show_source(source: dict) -> None:
    back("All data", open_list)
    page_title(source_label(source), about_source(source))
    if is_admin():
        manage_as_admin(source)
    else:
        manage_as_owner(source)
