from ui.session import current_user, is_admin
from ui.views.sources.uploads import is_upload, kind_name


def can_manage(source: dict) -> bool:
    """Admins manage every source; users the files they uploaded."""
    is_mine = source.get("owner_id") == current_user().get("id")
    return is_admin() or (is_upload(source) and is_mine)


def about_source(source: dict, added_by: str | None = None) -> str:
    """What it is and who can use it, in a few words."""
    parts = [kind_name(source)]
    if is_admin():
        parts.append("everyone" if source.get("open_to_all") else "selected people")
    elif can_manage(source):
        parts.append("only you and admins")
    if added_by:
        parts.append(f"added by {added_by}")
    return " · ".join(parts)
