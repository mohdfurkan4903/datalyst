"""Groups of users, and what their members may use through each way in."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from datalyst.metastore import Metastore, discover_migrations
from datalyst.metastore.migrator import migrate
from tests.integration.api_client import login, user_id
from tests.integration.test_mcp import call, new_token
from tests.unit.fakes import sql_reply

pytestmark = pytest.mark.integration

ORDERS_CSV = b"id,total\n1,10\n2,20\n"


def add_group(api, admin, name="Sales", user_ids=()):
    response = api.post(
        "/api/groups", headers=admin, json={"name": name, "user_ids": list(user_ids)}
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def change_group(api, admin, group, **fields):
    response = api.patch(f"/api/groups/{group}", headers=admin, json=fields)
    assert response.status_code == 200, response.text
    return response.json()


def share(api, admin, source, *, user_ids=(), group_ids=()):
    response = api.put(
        f"/api/sources/{source}/access",
        headers=admin,
        json={
            "open_to_all": False,
            "user_ids": list(user_ids),
            "group_ids": list(group_ids),
        },
    )
    assert response.status_code == 200, response.text


def usable(api, headers):
    return [s["name"] for s in api.get("/api/sources", headers=headers).json()]


def upload(api, headers, name, **fields):
    response = api.post(
        "/api/sources/upload",
        headers=headers,
        data={"name": name, **fields},
        files={"file": ("orders.csv", ORDERS_CSV)},
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def uma(api, admin, analyst):
    return user_id(api, admin)


@pytest.fixture
def olu(api, admin, other):
    return user_id(api, admin, "other@example.com")


# Making groups ---------------------------------------------------------------


def test_groups_are_made_changed_and_deleted(api, admin, uma, olu, shop):
    assert api.get("/api/groups", headers=admin).json() == []
    sales = add_group(api, admin, "  Sales   team ", [uma, uma])
    share(api, admin, shop, group_ids=[sales])
    assert api.get("/api/groups", headers=admin).json() == [
        {"id": sales, "name": "Sales team", "user_ids": [uma], "source_ids": [shop]}
    ]

    assert change_group(api, admin, sales, name="Verkauf")["user_ids"] == [uma]
    assert change_group(api, admin, sales, user_ids=[olu])["name"] == "Verkauf"
    assert change_group(api, admin, sales, user_ids=[])["user_ids"] == []
    assert change_group(api, admin, sales)["source_ids"] == [shop]

    assert api.delete(f"/api/groups/{sales}", headers=admin).status_code == 204
    assert api.get("/api/groups", headers=admin).json() == []


def test_groups_are_listed_by_name(api, admin):
    for name in ("sales", "Finance", "बिक्री", "HR"):
        add_group(api, admin, name)
    listed = [g["name"] for g in api.get("/api/groups", headers=admin).json()]
    assert listed[:3] == ["Finance", "HR", "sales"]


@pytest.mark.parametrize("name", ["", "   ", "\u200b", "x" * 81])
def test_a_group_needs_a_proper_name(api, admin, name):
    refused = api.post("/api/groups", headers=admin, json={"name": name})
    assert refused.status_code == 400, refused.text
    sales = add_group(api, admin)
    renamed = api.patch(f"/api/groups/{sales}", headers=admin, json={"name": name})
    assert renamed.status_code == 400


def test_two_groups_cannot_have_the_same_name(api, admin):
    add_group(api, admin, "Sales")
    finance = add_group(api, admin, "Finance")
    again = api.post("/api/groups", headers=admin, json={"name": "SALES"})
    assert again.status_code == 400
    assert "exists" in again.json()["error"]["message"]
    renamed = api.patch(
        f"/api/groups/{finance}", headers=admin, json={"name": "sales", "user_ids": []}
    )
    assert renamed.status_code == 400
    assert change_group(api, admin, finance, name="FINANCE")["name"] == "FINANCE"


def test_groups_and_users_that_do_not_exist_are_refused(api, admin, uma, shop):
    sales = add_group(api, admin, user_ids=[uma])
    for method, path, body in (
        ("POST", "/api/groups", {"name": "New", "user_ids": [9999]}),
        ("PATCH", f"/api/groups/{sales}", {"name": "New", "user_ids": [9999]}),
        ("PATCH", "/api/groups/9999", {"name": "New"}),
        ("DELETE", "/api/groups/9999", None),
        (
            "PUT",
            f"/api/sources/{shop}/access",
            {"open_to_all": False, "group_ids": [sales, 9999]},
        ),
    ):
        response = api.request(method, path, headers=admin, json=body)
        assert response.status_code == 404, (method, path, response.text)
    # A refused change leaves nothing half done.
    [group] = api.get("/api/groups", headers=admin).json()
    assert (group["name"], group["user_ids"], group["source_ids"]) == (
        "Sales",
        [uma],
        [],
    )


def test_only_admins_see_or_change_groups(api, admin, analyst, uma):
    sales = add_group(api, admin)
    for headers, status in ((analyst, 403), ({}, 401)):
        for method, path, body in (
            ("GET", "/api/groups", None),
            ("POST", "/api/groups", {"name": "Mine", "user_ids": [uma]}),
            ("PATCH", f"/api/groups/{sales}", {"user_ids": [uma]}),
            ("DELETE", f"/api/groups/{sales}", None),
        ):
            response = api.request(method, path, headers=headers, json=body)
            assert response.status_code == status, (method, path, response.text)


def test_a_group_saved_by_many_at_once_stays_whole(api, admin, uma, olu):
    sales = add_group(api, admin)
    choices = [[uma], [olu], [uma, olu], []] * 5
    with ThreadPoolExecutor(8) as pool:
        saved = list(
            pool.map(
                lambda ids: (
                    api.patch(
                        f"/api/groups/{sales}", headers=admin, json={"user_ids": ids}
                    ).status_code
                ),
                choices,
            )
        )
    assert set(saved) == {200}
    [group] = api.get("/api/groups", headers=admin).json()
    assert group["user_ids"] in choices


def test_two_admins_who_change_the_same_group_both_succeed(api, admin, uma, olu):
    sales = add_group(api, admin, user_ids=[uma])
    change_group(api, admin, sales, user_ids=[], known_user_ids=[uma])
    # This one still saw Uma in the group, and only adds Olu.
    changed = change_group(api, admin, sales, user_ids=[uma, olu], known_user_ids=[uma])
    assert changed["user_ids"] == [olu]


# Who may use a source --------------------------------------------------------


def test_members_use_the_sources_of_their_group(
    api, admin, analyst, other, uma, olu, shop
):
    sales = add_group(api, admin, user_ids=[uma])
    share(api, admin, shop, group_ids=[sales])
    assert usable(api, analyst) == ["shop"]
    assert usable(api, other) == []

    # Joining and leaving count at once, for someone already signed in.
    change_group(api, admin, sales, user_ids=[olu])
    assert usable(api, analyst) == []
    assert usable(api, other) == ["shop"]
    refused = api.post(
        f"/api/sources/{shop}/ask", headers=analyst, json={"question": "hi"}
    )
    assert refused.status_code == 403


def test_access_adds_up_over_groups_and_picked_people(api, admin, analyst, uma, shop):
    sales = add_group(api, admin, "Sales", [uma])
    finance = add_group(api, admin, "Finance", [uma])
    share(api, admin, shop, user_ids=[uma], group_ids=[sales, finance])

    change_group(api, admin, sales, user_ids=[])
    assert usable(api, analyst) == ["shop"]
    api.delete(f"/api/groups/{finance}", headers=admin)
    assert usable(api, analyst) == ["shop"]  # still picked by name
    share(api, admin, shop, group_ids=[sales])
    assert usable(api, analyst) == []


def test_deleting_a_group_never_opens_its_source(api, admin, analyst, uma, shop):
    sales = add_group(api, admin, user_ids=[uma])
    share(api, admin, shop, group_ids=[sales])
    api.delete(f"/api/groups/{sales}", headers=admin)
    assert usable(api, analyst) == []
    access = api.get(f"/api/sources/{shop}/access", headers=admin).json()
    assert access == {"open_to_all": False, "user_ids": [], "group_ids": []}
    assert usable(api, admin) == ["shop"]


def test_a_program_that_does_not_know_groups_leaves_them(api, admin, uma, olu, shop):
    sales = add_group(api, admin, user_ids=[uma])
    share(api, admin, shop, group_ids=[sales])
    changed = api.put(
        f"/api/sources/{shop}/access",
        headers=admin,
        json={"open_to_all": False, "user_ids": [olu]},
    )
    assert changed.json() == {
        "open_to_all": False,
        "user_ids": [olu],
        "group_ids": [sales],
    }


def test_groups_follow_people_and_sources_that_are_deleted(api, admin, uma, olu, shop):
    sales = add_group(api, admin, user_ids=[uma, olu])
    share(api, admin, shop, group_ids=[sales])
    assert api.delete(f"/api/users/{uma}", headers=admin).status_code == 204
    assert api.delete(f"/api/sources/{shop}", headers=admin).status_code == 204
    [group] = api.get("/api/groups", headers=admin).json()
    assert (group["user_ids"], group["source_ids"]) == ([olu], [])


def test_a_group_gives_no_admin_rights_and_an_admin_needs_none(
    api, admin, analyst, uma, shop
):
    sales = add_group(
        api, admin, user_ids=[uma, user_id(api, admin, "admin@example.com")]
    )
    share(api, admin, shop, group_ids=[sales])
    for method, path in (
        ("GET", f"/api/sources/{shop}/access"),
        ("GET", f"/api/sources/{shop}/connection"),
        ("DELETE", f"/api/sources/{shop}"),
    ):
        assert api.request(method, path, headers=analyst).status_code == 403

    # Someone who stops being an admin keeps only what their groups give.
    api.patch(f"/api/users/{uma}", headers=admin, json={"role": "admin"})
    hidden = upload(api, admin, "hidden", open_to_all="false")
    promoted = login(api, "analyst@example.com", "analyst-password-123")
    assert sorted(usable(api, promoted)) == ["hidden", "shop"]
    api.patch(f"/api/users/{uma}", headers=admin, json={"role": "analyst"})
    demoted = login(api, "analyst@example.com", "analyst-password-123")
    assert usable(api, demoted) == ["shop"]
    assert hidden["open_to_all"] is False


def test_leaving_a_group_closes_every_way_in(api, admin, analyst, uma, shop, replies):
    sales = add_group(api, admin, user_ids=[uma])
    share(api, admin, shop, group_ids=[sales])
    secret = new_token(api, analyst)["secret"]
    api.get(f"/api/sources/{shop}/tables", headers=admin)  # reads the structure

    replies(sql_reply("SELECT count(*) AS n FROM orders"))
    answered = api.post(
        "/api/ask", headers=analyst, json={"question": "How many orders?"}
    )
    assert answered.json()["source"]["id"] == shop
    rows, error = call(api, secret, "run_sql", sql="SELECT 1 AS n", source="shop")
    assert error is None and rows

    change_group(api, admin, sales, user_ids=[])

    listed, _ = call(api, secret, "list_sources")
    assert listed["sources"] == []
    for tool, arguments in (
        ("describe_source", {"source": "shop"}),
        ("ask", {"question": "How many orders?", "source": str(shop)}),
        ("run_sql", {"sql": "SELECT 1", "source": "shop"}),
    ):
        assert "cannot use any data source" in call(api, secret, tool, **arguments)[1]
    for method, path, body in (
        ("GET", f"/api/sources/{shop}", None),
        ("GET", f"/api/sources/{shop}/tables", None),
        ("POST", f"/api/sources/{shop}/query", {"sql": "SELECT 1"}),
        ("POST", f"/api/sources/{shop}/ask", {"question": "How many orders?"}),
        ("POST", "/api/ask", {"question": "How many orders?"}),
        ("POST", "/api/ask", {"question": "How many orders?", "source_id": shop}),
    ):
        response = api.request(method, path, headers=analyst, json=body)
        assert response.status_code == 403, (method, path, response.text)


# Adding a source that isn't open to everyone ----------------------------------


def test_an_admin_can_add_a_source_that_is_closed_from_the_start(api, admin, analyst):
    created = api.post(
        "/api/sources",
        headers=admin,
        json={"name": "secret", "url": api.database_url, "open_to_all": False},
    )
    assert created.status_code == 201, created.text
    assert (
        upload(api, admin, "secret-file", open_to_all="false")["open_to_all"] is False
    )
    assert usable(api, analyst) == []
    assert upload(api, admin, "open-file")["open_to_all"] is True
    assert usable(api, analyst) == ["open-file"]


def test_what_a_user_uploads_stays_private_whatever_they_send(api, analyst, other):
    assert upload(api, analyst, "mine", open_to_all="true")["open_to_all"] is False
    assert usable(api, other) == []
    assert usable(api, analyst) == ["mine"]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"user_ids": []},
        {"user_ids": [], "group_ids": []},
        {"open_to_al": False, "user_ids": []},
        {"open_to_all": False, "users": []},
    ],
)
def test_access_is_never_guessed(api, admin, analyst, shop, body):
    share(api, admin, shop)
    path = f"/api/sources/{shop}/access"
    assert api.put(path, headers=admin, json=body).status_code == 422
    assert usable(api, analyst) == []


def test_a_misspelt_field_never_opens_a_source(api, admin, analyst, shop):
    share(api, admin, shop)
    misspelt = {"name": "new", "open_to_al": False}
    for path, body in (
        ("/api/sources", {"url": "postgresql://u:p@localhost/x"}),
        ("/api/sources/s3", {"bucket": "acme"}),
        ("/api/sources/google-sheets", {"links": ["https://x.example"]}),
    ):
        response = api.post(path, headers=admin, json=misspelt | body)
        assert response.status_code == 422, (path, response.text)
        assert "open_to_al" in response.json()["error"]["message"]
    # Access has an address of its own: this would have changed nothing.
    closing = {"open_to_all": False}
    changed = api.patch(f"/api/sources/{shop}", headers=admin, json=closing)
    assert changed.status_code == 422
    assert usable(api, analyst) == []


# Upgrading -------------------------------------------------------------------


def test_an_upgrade_keeps_who_may_use_what(temporary_database):
    before_groups = [m for m in discover_migrations() if m.version < "0003"]
    with Metastore.connect(temporary_database("upgrade")) as metastore:
        migrate(metastore.pool, before_groups)
        with metastore.pool.connection() as conn:
            conn.execute(
                """
                INSERT INTO users (email, password_hash) VALUES ('u@x.io', 'x'), ('v@x.io', 'x');
                INSERT INTO data_sources (name, kind, connection_url, open_to_all) VALUES
                    ('open', 'postgresql', 'x', true), ('picked', 'postgresql', 'x', false),
                    ('closed', 'postgresql', 'x', false);
                INSERT INTO source_users (source_id, user_id) VALUES (2, 1);
                """
            )
        assert metastore.migrate()[0] == "0003_groups"
        assert metastore.sources.usable_by(1) == {1, 2}
        assert metastore.sources.usable_by(2) == {1}
        assert metastore.sources.access(2).user_ids == [1]
        assert metastore.groups.all() == []


def test_two_admins_can_share_a_source_at_once(api, admin, analyst, shop):
    url = f"/api/sources/{shop}/access"
    first = user_id(api, admin)
    zoe = {"email": "zoe@example.com", "password": "long-enough-password"}
    second = api.post("/api/users", headers=admin, json=zoe).json()["id"]
    # Both looked before anyone was chosen.
    seen = {"known_user_ids": [], "known_group_ids": []}
    for person in (first, second):
        body = {"open_to_all": False, "user_ids": [person], "group_ids": [], **seen}
        assert api.put(url, headers=admin, json=body).status_code == 200
    assert api.get(url, headers=admin).json()["user_ids"] == sorted([first, second])
    # Without them, the list is the whole list, as before.
    body = {"open_to_all": False, "user_ids": [second]}
    assert api.put(url, headers=admin, json=body).json()["user_ids"] == [second]
