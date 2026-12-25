"""Google Sheets over the API, and kept up to date by the worker."""

import pytest

from datalyst.config import Settings
from datalyst.core.models import SourceStatus
from datalyst.sync import (
    DataSourceProvider,
    JobContext,
    SyncWorker,
    check_source_request,
)
from tests import fake_google
from tests.fake_google import ORDERS, sheet_id, workbook

pytestmark = pytest.mark.integration

URL = "/api/sources/google-sheets"
KEY = fake_google.service_account_key()


@pytest.fixture
def google(monkeypatch):
    return fake_google.install(monkeypatch)


def add(api, headers, *links, name="shop", **more):
    body = {"name": name, "links": list(links), **more}
    return api.post(URL, headers=headers, json=body)


def test_a_user_adds_changes_and_deletes_sheets(api, admin, analyst, other, google):
    shop = google.add("Shop", workbook({"Orders": ORDERS}))
    created = add(api, analyst, shop)
    assert created.status_code == 201, created.text
    source = created.json()
    assert (source["kind"], source["open_to_all"]) == ("google-sheets", False)
    url = f"/api/sources/{source['id']}"

    about = api.get(f"{url}/google-sheets", headers=analyst).json()
    assert about["service_account"] is None
    assert [(s["title"], s["tables"]) for s in about["sheets"]] == [
        ("Shop", ["orders"])
    ]

    # Theirs alone.
    assert source["id"] not in [
        s["id"] for s in api.get("/api/sources", headers=other).json()
    ]
    for method, path in (("get", ""), ("post", "/refresh")):
        answer = getattr(api, method)(f"{url}/google-sheets{path}", headers=other)
        assert answer.status_code == 403
    assert api.get(f"{url}/connection", headers=analyst).status_code == 403

    staff = google.add("Staff", workbook({"People": ORDERS}), shared=False)
    changed = api.put(
        f"{url}/google-sheets",
        headers=analyst,
        json={"links": [shop, staff], "service_account_key": KEY},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["service_account"] == fake_google.EMAIL
    names = [t["name"] for t in api.get(f"{url}/tables", headers=analyst).json()]
    assert sorted(names) == ["orders", "people"]

    # The key stays when it is not sent, and nothing changes if a sheet fails.
    kept = api.put(f"{url}/google-sheets", headers=analyst, json={"links": [staff]})
    assert kept.status_code == 200, kept.text
    failed = api.put(
        f"{url}/google-sheets",
        headers=analyst,
        json={"links": [staff], "service_account_key": ""},
    )
    assert failed.status_code == 400 and "not shared by link" in failed.text
    about = api.get(f"{url}/google-sheets", headers=analyst).json()
    assert about["service_account"] and [s["title"] for s in about["sheets"]] == [
        "Staff"
    ]
    shown = api.get(f"{url}/connection", headers=admin).text
    assert '"has_key":true' in shown and "PRIVATE" not in shown

    assert api.delete(url, headers=analyst).status_code == 204
    assert api.get(url, headers=admin).status_code == 404


def test_what_is_refused(api, admin, analyst, google):
    shop = google.add("Shop", workbook({"Orders": ORDERS}))
    before = api.get("/api/sources", headers=admin).json()
    assert add(api, {}, shop).status_code == 401
    for links in (["nonsense"], [" "], [fake_google.link("gone")]):
        assert add(api, admin, *links).status_code == 400
    assert add(api, admin).status_code == 422
    assert add(api, admin, shop, service_account_key="{}").status_code == 400
    body = {"name": "x", "url": "google-sheets://" + "a" * 32}
    assert api.post("/api/sources", headers=admin, json=body).status_code == 400
    api.put(
        "/api/settings", headers=admin, json={"values": {"files.user_uploads": False}}
    )
    assert add(api, analyst, shop).status_code == 403
    assert api.get("/api/sources", headers=admin).json() == before


def test_with_uploads_off_only_admins_change_the_sheets(api, admin, analyst, google):
    shop = google.add("Shop", workbook({"Orders": ORDERS}))
    more = google.add("More", workbook({"Others": ORDERS}))
    address = f"/api/sources/{add(api, analyst, shop).json()['id']}/google-sheets"
    switch = {"values": {"files.user_uploads": False}}
    api.put("/api/settings", headers=admin, json=switch)

    both = {"links": [shop, more]}
    assert api.put(address, headers=analyst, json=both).status_code == 403
    assert len(api.get(address, headers=analyst).json()["sheets"]) == 1
    # What is there is still kept up to date.
    assert api.post(f"{address}/refresh", headers=analyst).status_code == 200
    changed = api.put(address, headers=admin, json=both)
    assert changed.status_code == 200 and len(changed.json()["sheets"]) == 2


@pytest.fixture
def worker(metastore, config):
    settings = Settings(files_dir=config.current().files_dir)
    context = JobContext(metastore, DataSourceProvider(settings, metastore), 200)
    worker = SyncWorker(context, worker_id="sheets-test")
    yield worker
    worker.close()


def test_the_worker_keeps_them_up_to_date(api, admin, google, metastore, worker):
    shop = google.add("Shop", workbook({"Orders": ORDERS}))
    source_id = add(api, admin, shop).json()["id"]

    def check():
        metastore.jobs.enqueue(check_source_request(source_id))
        worker.drain()
        found = metastore.catalog.load_schema(source_id).tables
        return {t.name: t.row_estimate for t in found}, metastore.sources.get(source_id)

    found, source = check()
    assert found == {"orders": 2} and source.status == SourceStatus.READY
    file = google.files[sheet_id("Shop")]
    file["content"] = workbook({"Orders": [*ORDERS, ["A-3", 1]], "Staff": ORDERS})
    assert check()[0] == {"orders": 3, "staff": 2}

    file["shared"] = False
    found, source = check()
    assert found == {"orders": 3, "staff": 2}  # still there to ask about
    assert source.status == SourceStatus.ERROR
    assert "not shared by link" in source.status_detail

    file.update(shared=True, content=workbook({"Staff": ORDERS}))
    refreshed = api.post(
        f"/api/sources/{source_id}/google-sheets/refresh", headers=admin
    )
    assert refreshed.json()["sheets"][0]["tables"] == ["staff"]
    found, source = check()
    assert found == {"staff": 2} and source.status == SourceStatus.READY
