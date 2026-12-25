"""SQLite sources from the API to the answer: files on the server and uploads."""

import sqlite3

import pytest

from datalyst.config import Settings, get_boot_settings
from datalyst.core.models import JobStatus, SemanticType, SourceStatus
from datalyst.sync import DataSourceProvider, JobContext, SyncWorker
from tests.sqlite_files import make

pytestmark = pytest.mark.integration

PAID = "SELECT count(*) AS n FROM main.orders WHERE status = 'paid'"


@pytest.fixture
def server_folder(tmp_path, monkeypatch):
    folder = tmp_path / "sqlite"
    make(folder / "shop.db")
    monkeypatch.setenv("DATALYST_SQLITE_DIR", str(folder))
    get_boot_settings.cache_clear()
    yield folder
    get_boot_settings.cache_clear()


@pytest.fixture
def worker(metastore, files_dir):
    settings = Settings(files_dir=str(files_dir))
    context = JobContext(metastore, DataSourceProvider(settings, metastore), 200)
    worker = SyncWorker(context, worker_id="sqlite-test")
    yield worker
    worker.close()


def drain(metastore, worker):
    worker.drain()
    with metastore.pool.connection() as conn:
        conn.execute("UPDATE sync_jobs SET run_after = now()")
    worker.drain()


def upload(api, headers, name, path):
    return api.post(
        "/api/sources/upload",
        headers=headers,
        data={"name": name},
        files={"file": (path.name, path.read_bytes())},
    )


def replace(api, headers, source, path):
    return api.put(
        f"/api/sources/{source}/database",
        headers=headers,
        files={"file": (path.name, path.read_bytes())},
    )


def query(api, headers, source, sql):
    return api.post(f"/api/sources/{source}/query", headers=headers, json={"sql": sql})


def test_a_file_on_the_server_is_synced_profiled_and_linked(
    metastore, worker, server_folder
):
    info = metastore.sources.create("live", "sqlite", "sqlite:///shop.db")
    drain(metastore, worker)

    failed = [
        j for j in metastore.jobs.recent(info.id, 100) if j.status == JobStatus.FAILED
    ]
    assert failed == []
    assert metastore.sources.get(info.id).status == SourceStatus.READY
    schema = metastore.catalog.load_schema(info.id)
    orders = {c.name: c for c in schema.get_table("main.orders").columns}
    assert {v.value for v in orders["status"].profile.top_values} == {
        "new",
        "paid",
        "shipped",
    }
    joined = {c.name: c for c in schema.get_table("main.Customers").columns}["joined"]
    assert joined.profile.semantic_type == SemanticType.DATE_TEXT
    links = {
        (r["child"], r["parent"]) for r in metastore.catalog.relationships(info.id)
    }
    assert ("main.orders.customer_id", "main.Customers.id") in links


def test_names_with_slashes_and_dots_can_be_described_and_linked(
    api, admin, metastore, worker, server_folder
):
    make(
        server_folder / "odd.db",
        'CREATE TABLE "in/out" (id INTEGER PRIMARY KEY, "P/E" REAL, "net.margin" REAL);'
        'CREATE TABLE other (id INTEGER PRIMARY KEY, "a.b" INTEGER);',
    )
    info = metastore.sources.create("odd", "sqlite", "sqlite:///odd.db")
    drain(metastore, worker)
    source = f"/api/sources/{info.id}"
    table = f"{source}/tables/main.in%2Fout"

    def describe(path, text):
        put = api.put(f"{path}/description", headers=admin, json={"description": text})
        assert put.status_code == 204, put.text

    describe(table, "Flows")
    describe(f"{table}/columns/P%2FE", "Price over earnings")
    describe(f"{table}/columns/net.margin", "After tax")
    found = api.get(table, headers=admin).json()
    assert found["description"] == "Flows"
    assert [c["description"] for c in found["columns"][1:]] == [
        "Price over earnings",
        "After tax",
    ]
    link = {"child": "main.in/out.net.margin", "parent": "main.other.a.b"}
    added = api.post(f"{source}/relationships", headers=admin, json=link)
    assert added.status_code == 201, added.text
    links = api.get(f"{source}/relationships", headers=admin).json()
    assert link in [{k: r[k] for k in link} for r in links]


def test_a_question_is_answered_from_live_data(
    api, admin, analyst, server_folder, metastore, worker, replies
):
    created = api.post(
        "/api/sources", headers=admin, json={"name": "live", "url": "sqlite:///shop.db"}
    )
    assert created.status_code == 201, created.text
    source = created.json()["id"]
    assert created.json()["kind"] == "sqlite"
    drain(metastore, worker)
    replies(f"```sql\n{PAID}\n```", f"```sql\n{PAID}\n```")

    ask = {"question": "How many paid orders?"}
    first = api.post(f"/api/sources/{source}/ask", headers=analyst, json=ask).json()
    assert first["result"]["rows"] == [[100]], first
    assert "SQLite" in str(replies.llm.prompts[0])

    app = sqlite3.connect(server_folder / "shop.db")
    app.execute("INSERT INTO orders (id, customer_id, status) VALUES (900, 1, 'paid')")
    app.commit()
    app.close()
    second = api.post(f"/api/sources/{source}/ask", headers=analyst, json=ask).json()
    assert second["result"]["rows"] == [[101]]


def test_only_admins_reach_server_files_and_only_in_the_folder(
    api, admin, analyst, server_folder, files_dir
):
    make(server_folder.parent / "secret.db", "CREATE TABLE t (a)")
    mine = upload(api, analyst, "mine", server_folder / "shop.db")
    folder = next(files_dir.iterdir()).name
    before = len(api.get("/api/sources", headers=admin).json())
    body = {"name": "x", "url": "sqlite:///shop.db"}
    assert api.post("/api/sources", headers=analyst, json=body).status_code == 403
    for url, message in (
        ("sqlite:///../secret.db", "in the server's folder"),
        (f"sqlite:///{server_folder.parent}/secret.db", "no file"),
        ("sqlite:///nope.db", "no file"),
        # The address of someone's upload can't be typed in.
        (f"sqlite-upload://{folder}", "Upload a file"),
        (f"files://{folder}", "Upload a file"),
        (f"google-sheets://{folder}", "add a Google Sheet"),
    ):
        for path, sent in (
            ("/api/sources", {"name": "x", "url": url}),
            ("/api/sources/test-connection", {"connection": {"url": url}}),
        ):
            response = api.post(path, headers=admin, json=sent)
            assert response.status_code == 400, (url, response.text)
            assert message in response.json()["error"]["message"]
    assert len(api.get("/api/sources", headers=admin).json()) == before
    edit = api.patch(
        f"/api/sources/{mine.json()['id']}",
        headers=admin,
        json={"url": "sqlite:///shop.db"},
    )
    assert edit.status_code == 400


def test_server_files_are_off_until_the_folder_is_set(api, admin, monkeypatch):
    monkeypatch.setenv("DATALYST_SQLITE_DIR", "")
    get_boot_settings.cache_clear()
    response = api.post(
        "/api/sources", headers=admin, json={"name": "x", "url": "sqlite:///shop.db"}
    )
    get_boot_settings.cache_clear()
    assert response.status_code == 400
    assert "DATALYST_SQLITE_DIR" in response.json()["error"]["message"]


def test_the_connection_can_be_shown_and_edited(api, admin, server_folder):
    make(server_folder / "sub" / "my shop.db")
    source = api.post(
        "/api/sources", headers=admin, json={"name": "live", "url": "sqlite:///shop.db"}
    ).json()["id"]
    changed = api.patch(
        f"/api/sources/{source}",
        headers=admin,
        json={"connection": {"url": "sqlite:///sub/my%20shop.db"}},
    )
    assert changed.status_code == 200, changed.text
    shown = api.get(f"/api/sources/{source}/connection", headers=admin).json()
    assert (shown["kind"], shown["database"]) == ("sqlite", "sub/my shop.db")
    bad = api.patch(
        f"/api/sources/{source}",
        headers=admin,
        json={"connection": {"url": "sqlite:///shop.db", "tls": {"mode": "require"}}},
    )
    assert bad.status_code == 400
    # Deleting the source leaves the server's own file alone.
    assert api.delete(f"/api/sources/{source}", headers=admin).status_code == 204
    assert (server_folder / "sub" / "my shop.db").exists()


@pytest.mark.parametrize("url", ["", "nonsense", "sqlite://"])
def test_a_wrong_address_in_an_edit_is_explained(api, admin, server_folder, url):
    source = _live_source(api, admin)
    response = api.patch(f"/api/sources/{source}", headers=admin, json={"url": url})
    assert response.status_code == 400, response.text
    shown = api.get(f"/api/sources/{source}/connection", headers=admin).json()
    assert shown["database"] == "shop.db"


def test_null_in_an_edit_changes_nothing(api, admin, server_folder):
    source = _live_source(api, admin)
    before = api.get(f"/api/sources/{source}", headers=admin).json()
    nothing = dict.fromkeys(
        ("include_schemas", "llm_data_policy", "sync_interval_seconds")
    )
    response = api.patch(f"/api/sources/{source}", headers=admin, json=nothing)
    assert response.status_code == 200, response.text
    settings = {name: response.json()[name] for name in nothing}
    assert settings == {name: before[name] for name in nothing}


def _live_source(api, admin) -> int:
    response = api.post(
        "/api/sources", headers=admin, json={"name": "live", "url": "sqlite:///shop.db"}
    )
    return response.json()["id"]


def test_with_uploads_off_only_admins_replace_a_database(
    api, admin, analyst, tmp_path, files_dir
):
    shop = make(tmp_path / "shop.sqlite3")
    source = upload(api, analyst, "ann-shop", shop).json()["id"]
    switch = {"values": {"files.user_uploads": False}}
    api.put("/api/settings", headers=admin, json=switch)
    assert replace(api, analyst, source, shop).status_code == 403
    saved = api.get(f"/api/sources/{source}/database", headers=analyst)
    assert saved.status_code == 200
    assert replace(api, admin, source, shop).status_code == 200


def test_a_user_uploads_a_private_database(
    api, admin, analyst, tmp_path, files_dir, metastore, worker
):
    shop = make(tmp_path / "shop.sqlite3")
    created = upload(api, analyst, "ann-shop", shop)
    assert created.status_code == 201, created.text
    source = created.json()["id"]
    assert created.json()["kind"] == "sqlite-upload"
    assert created.json()["open_to_all"] is False
    drain(metastore, worker)
    assert metastore.sources.get(source).status == SourceStatus.READY
    assert query(api, analyst, source, PAID).json()["rows"] == [[100]]
    for sql in ("DELETE FROM orders", "ATTACH 'x' AS y", "PRAGMA table_list"):
        assert query(api, analyst, source, sql).status_code == 400

    api.post(
        "/api/users",
        headers=admin,
        json={"email": "bob@example.com", "password": "bob-password-1", "name": "Bob"},
    )
    token = api.post(
        "/api/auth/login",
        json={"email": "bob@example.com", "password": "bob-password-1"},
    ).json()["access_token"]
    bob = {"Authorization": f"Bearer {token}"}
    assert query(api, bob, source, PAID).status_code == 403
    assert replace(api, bob, source, shop).status_code == 403
    assert api.get(f"/api/sources/{source}/database", headers=bob).status_code == 403

    newer = make(
        tmp_path / "newer.db", "CREATE TABLE only (a); INSERT INTO only VALUES (7)"
    )
    swapped = replace(api, analyst, source, newer)
    assert swapped.status_code == 200 and swapped.json()["tables"] == 1
    drain(metastore, worker)
    tables = [t.name for t in metastore.catalog.load_schema(source).tables]
    assert tables == ["only"]
    assert query(api, analyst, source, "SELECT a FROM only").json()["rows"] == [[7]]

    # Not a folder of table files, and not one to connect to.
    assert api.get(f"/api/sources/{source}/files", headers=analyst).status_code == 400
    assert api.delete(f"/api/sources/{source}", headers=analyst).status_code == 204
    assert list(files_dir.iterdir()) == []


def test_uploads_follow_the_same_rules_as_other_files(
    api, admin, analyst, tmp_path, files_dir
):
    small = make(tmp_path / "small.db", "CREATE TABLE t (a); INSERT INTO t VALUES (1)")
    text = tmp_path / "text.db"
    text.write_text("not a database")
    refused = upload(api, analyst, "bad", text)
    assert refused.status_code == 400
    assert "'text.db' is not a SQLite 3 database" in refused.json()["error"]["message"]
    big = tmp_path / "big.db"
    big.write_bytes(small.read_bytes() + b"\0" * 1_100_000)
    assert "larger than" in upload(api, analyst, "bad", big).json()["error"]["message"]
    assert not files_dir.exists() or list(files_dir.iterdir()) == []

    assert upload(api, analyst, "one", small).status_code == 201
    assert upload(api, analyst, "two", small).status_code == 201
    third = upload(api, analyst, "three", small)
    assert third.status_code == 400 and "up to 2" in third.json()["error"]["message"]

    attached = api.post(
        "/api/sources/personal/files",
        headers=analyst,
        files=[("files", ("small.db", small.read_bytes()))],
    )
    assert attached.status_code == 400
    assert "new source of its own" in attached.json()["error"]["message"]

    # Removing the user removes their private databases.
    users = api.get("/api/users", headers=admin).json()
    ann = next(u["id"] for u in users if u["email"] == "analyst@example.com")
    assert api.delete(f"/api/users/{ann}", headers=admin).status_code == 204
    assert api.get("/api/sources", headers=admin).json() == []
    assert list(files_dir.iterdir()) == []
