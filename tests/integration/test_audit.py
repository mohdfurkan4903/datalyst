"""Who changed what can be looked up."""

import logging

import pytest

from datalyst.metastore.repositories import AuditRepository

pytestmark = pytest.mark.integration

ORDERS_CSV = b"id,total\n1,10\n2,20\n"
PASSWORD = "a-new-password-1"


def changes(api, admin, **params):
    """What was recorded, oldest first and without the sign-ins."""
    found = api.get("/api/audit", headers=admin, params=params)
    assert found.status_code == 200, found.text
    entries = [e for e in reversed(found.json()) if e["action"] != "Signed in"]
    return [(e["action"], e["target"], e["details"]) for e in entries]


def add_person(api, admin, email="uma@x.io"):
    body = {"email": email, "password": PASSWORD, "name": "Uma", "role": "analyst"}
    return api.post("/api/users", headers=admin, json=body).json()["id"]


def test_changes_to_people_and_groups_are_kept(api, admin):
    uma = add_person(api, admin)
    before = changes(api, admin)
    url = f"/api/users/{uma}"
    api.patch(url, headers=admin, json={"role": "admin", "password": PASSWORD + "2"})
    api.patch(url, headers=admin, json={"active": False})
    group = {"name": "Sales", "user_ids": [uma]}
    group = api.post("/api/groups", headers=admin, json=group).json()["id"]
    change = {"name": "EU", "user_ids": []}
    api.patch(f"/api/groups/{group}", headers=admin, json=change)
    api.patch(f"/api/groups/{group}", headers=admin, json=change)  # changes nothing
    api.delete(f"/api/groups/{group}", headers=admin)
    api.delete(url, headers=admin)
    assert changes(api, admin)[len(before) :] == [
        ("Changed a person", "uma@x.io", "role: analyst → admin"),
        ("Set a new password", "uma@x.io", ""),
        ("Changed a person", "uma@x.io", "can sign in: yes → no"),
        ("Added a group", "Sales", "uma@x.io"),
        ("Changed a group", "Sales", "name: Sales → EU; removed uma@x.io"),
        ("Deleted a group", "EU", ""),
        ("Deleted a person", "uma@x.io", ""),
    ]


def test_changes_to_sources_and_who_can_use_them_are_kept(api, admin, database_url):
    uma = add_person(api, admin)
    before = changes(api, admin)
    body = {"name": "shop", "url": database_url}
    source = api.post("/api/sources", headers=admin, json=body).json()["id"]
    url = f"/api/sources/{source}"
    api.patch(
        url, headers=admin, json={"url": database_url, "llm_data_policy": "stats"}
    )
    access = {"open_to_all": False, "user_ids": [uma]}
    api.put(f"{url}/access", headers=admin, json=access)
    api.put(f"{url}/access", headers=admin, json={"open_to_all": False})
    api.delete(url, headers=admin)
    form = {"name": "sales"}
    files = {"file": ("orders.csv", ORDERS_CSV, "text/csv")}
    api.post("/api/sources/upload", headers=admin, data=form, files=files)
    assert changes(api, admin)[len(before) :] == [
        ("Added a source", "shop", "postgresql, for everyone"),
        (
            "Changed a source",
            "shop",
            "connection; what the AI model sees: rows → stats",
        ),
        ("Changed who can use a source", "shop", "people: uma@x.io"),
        ("Changed who can use a source", "shop", "only admins"),
        ("Deleted a source", "shop", ""),
        ("Added a source", "sales", "files, for everyone"),
    ]


def test_no_secret_is_kept(api, admin, database_url, metastore):
    values = {"llm.api_key": "sk-very-secret", "query.max_rows": 50}
    api.put("/api/settings", headers=admin, json={"values": values, "reset": []})
    body = {"name": "laptop", "days": 30}
    token = api.post("/api/tokens", headers=admin, json=body).json()
    api.delete(f"/api/tokens/{token['token']['id']}", headers=admin)
    kept = [entry.model_dump() for entry in metastore.audit.page()]
    shown = str(kept)
    assert "llm.api_key, query.max_rows" in shown
    assert "Made an access token" in shown and "Revoked an access token" in shown
    assert "sk-very-secret" not in shown and token["secret"] not in shown


def test_sign_ins_are_kept_and_wrong_passwords_are_in_the_log(api, admin, caplog):
    add_person(api, admin)
    with caplog.at_level(logging.INFO, "datalyst"):
        for email, password in (
            ("uma@x.io", PASSWORD),
            ("uma@x.io", "wrong-password"),
            ("my-password-typed-here", "x"),
        ):
            body = {"email": email, "password": password}
            api.post("/api/auth/login", json=body)
    [entry] = api.get("/api/audit?search=UMA&limit=1", headers=admin).json()
    assert (entry["person"], entry["action"]) == ("uma@x.io", "Signed in")
    assert entry["reference"]
    assert "Wrong password for uma@x.io" in caplog.text
    assert "my-password-typed-here" not in caplog.text


def test_only_admins_see_it_page_by_page(api, admin, analyst):
    assert api.get("/api/audit", headers=analyst).status_code == 403
    assert api.get("/api/audit").status_code == 401
    everything = api.get("/api/audit", headers=admin).json()
    assert len(everything) >= 2
    newest, second = everything[:2]
    after = {"before": newest["id"], "limit": 1}
    page = api.get("/api/audit", headers=admin, params=after).json()
    assert page == [second]
    assert api.get("/api/audit?search=100%25", headers=admin).json() == []


def test_a_change_counts_even_if_it_cannot_be_written_down(api, admin, monkeypatch):
    import psycopg

    def broken(*_):
        raise psycopg.OperationalError("no space left")

    monkeypatch.setattr(AuditRepository, "add", broken)
    body = {"name": "Sales", "user_ids": []}
    assert api.post("/api/groups", headers=admin, json=body).status_code == 201
