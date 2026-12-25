import pandas as pd
import streamlit as st

from ui.design import ago, on_date
from ui.session import client, is_admin, needed, succeeded


def show_connected_apps() -> None:
    everyone = is_admin() and st.toggle("Everyone's apps", key="apps-everyone")
    apps = needed(lambda: client().ai_tools.connections(everyone))
    if not apps:
        st.caption("No connected apps yet.")
        return
    rows = [_row(app, with_person=everyone) for app in apps]
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
    _disconnect({app["id"]: _label(app, with_person=everyone) for app in apps})


def _row(app: dict, with_person: bool) -> dict:
    row = {"Person": app["user_email"]} if with_person else {}
    return {
        **row,
        "App": app["name"],
        "Address": app["returns_to"],
        "Connected": on_date(app["created_at"]),
        "Last used": ago(app.get("last_used_at")),
        "Connect again by": on_date(app["expires_at"]),
    }


def _label(app: dict, with_person: bool) -> str:
    parts = [app["name"], app["returns_to"]]
    if with_person:
        parts.append(app["user_email"])
    parts.append(on_date(app["created_at"]))
    return " · ".join(parts)


def _disconnect(labels_by_id: dict[int, str]) -> None:
    with st.popover("Disconnect an app"):
        app_id = st.selectbox(
            "App",
            list(labels_by_id),
            format_func=labels_by_id.get,
            key="disconnect-choice",
        )
        st.caption("It stops working at once.")
        is_clicked = st.button("Disconnect", type="primary", key="disconnect-app")
        if is_clicked and succeeded(
            lambda: client().ai_tools.disconnect(app_id), "App disconnected"
        ):
            st.rerun()
