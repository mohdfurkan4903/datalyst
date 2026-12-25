from ui.session import is_admin, may_upload


def how_to_get_data() -> str:
    """For someone who can't use any data source yet."""
    if is_admin():
        return "Add a database or a file under Data, or attach a file with +."
    if may_upload():
        return (
            "Attach a CSV, Excel, Parquet or PDF file to start, or ask an admin for "
            "access to a data source."
        )
    return "Ask an admin for access to a data source."
