from datetime import UTC, datetime

import pandas as pd
import streamlit as st

from ui.design import ago, on_date, state_name
from ui.removing import choose_to_remove
from ui.session import client, is_admin, needed, succeeded


def show_tokens() -> None:
    everyone = is_admin() and st.toggle("Everyone's tokens", key="tokens-everyone")
    tokens = needed(lambda: client().ai_tools.tokens(everyone))
    if not tokens:
        st.caption("No access tokens yet.")
        return
    now = datetime.now(UTC)
    rows = [_row(token, now, with_person=everyone) for token in tokens]
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
    _revoke({token["id"]: _label(token, with_person=everyone) for token in tokens})


def _row(token: dict, now: datetime, with_person: bool) -> dict:
    row = {"Person": token["user_email"]} if with_person else {}
    has_expired = datetime.fromisoformat(token["expires_at"]) <= now
    return {
        **row,
        "Name": token["name"],
        "Token": _start_of(token),
        "Created": on_date(token["created_at"]),
        "Expires": on_date(token["expires_at"]),
        "Last used": ago(token.get("last_used_at")),
        "Status": state_name("expired" if has_expired else "active"),
    }


def _label(token: dict, with_person: bool) -> str:
    label = f"{token['name']} ({_start_of(token)})"
    return f"{label} · {token['user_email']}" if with_person else label


def _start_of(token: dict) -> str:
    return token["prefix"] + "…"


def _revoke(labels_by_id: dict[int, str]) -> None:
    token_id = choose_to_remove(
        "Revoke a token",
        "Token",
        labels_by_id,
        "Tools using it stop working at once.",
        "Revoke",
        key="revoke-token",
    )
    if token_id is not None and succeeded(
        lambda: client().ai_tools.delete_token(token_id), "Token revoked"
    ):
        st.rerun()
