"""Buckets over the API, and kept up to date by the worker."""

import json
from uuid import uuid4

import pytest

from datalyst.config import Settings
from datalyst.core.models import SourceStatus
from datalyst.sync import (
    DataSourceProvider,
    JobContext,
    SyncWorker,
    check_source_request,
)
from datalyst.sync import datasources as provider
from tests.buckets import storage

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def server():
    with storage() as server:
        yield server


@pytest.fixture
def bucket(server):
    settings = server.bucket(f"b-{uuid4().hex[:12]}")
    server.put(
        settings["bucket"],
        {
            "orders-1.csv": "id,n\n1,5\n",
            "orders-2.csv": "id,n\n2,6\n",
            "report.pdf": b"%PDF-1.4",
        },
    )
    return settings


@pytest.fixture
def worker(metastore, config):
    settings = Settings(files_dir=config.current().files_dir)
    context = JobContext(metastore, DataSourceProvider(settings, metastore), 200)
    worker = SyncWorker(context, worker_id="s3-test")
    yield worker
    worker.close()


def test_a_bucket_from_start_to_end(
    api, admin, analyst, server, bucket, metastore, worker, monkeypatch
):
    created = api.post(
        "/api/sources/s3", headers=admin, json={"name": "lake", **bucket}
    )
    assert created.status_code == 201, created.text
    source_id = created.json()["id"]
    url = f"/api/sources/{source_id}"

    def check():
        metastore.jobs.enqueue(check_source_request(source_id))
        worker.drain()
        found = metastore.catalog.load_schema(source_id).tables
        return {t.name: t.row_estimate for t in found}, metastore.sources.get(source_id)

    # Too much for one turn: the worker goes on by itself.
    refresh, turns = provider.S3Store.refresh, []

    def in_turns(self, bucket, most, seconds=300):
        turns.append(1)
        return refresh(self, bucket, most, 0 if len(turns) == 1 else 60)

    monkeypatch.setattr(provider.S3Store, "refresh", in_turns)
    found, source = check()
    assert found == {"orders": 2} and source.status == SourceStatus.READY
    assert len(turns) == 2

    rows = api.post(
        f"{url}/query", headers=analyst, json={"sql": "SELECT sum(n) FROM orders"}
    )
    assert rows.json()["rows"] == [[11]], rows.text

    shown = api.get(f"{url}/s3", headers=admin)
    assert "test-secret" not in shown.text and shown.json()["access_key"] == "test-key"
    [waiting] = shown.json()["pdfs"]
    assert (waiting["key"], waiting["checked"]) == ("report.pdf", False)
    assert api.get(f"{url}/s3", headers=analyst).status_code == 403

    pdf = api.get(f"{url}/s3/pdf", headers=admin, params={"key": "report.pdf"})
    assert pdf.content == b"%PDF-1.4"
    table = {"name": "costs", "columns": ["shop", "cost"], "rows": [["A", "5"]]}
    added = api.post(
        f"{url}/s3/pdf",
        headers=admin,
        data={"key": "report.pdf", "version": waiting["version"]},
        files={"file": ("report.pdf.json", json.dumps({"tables": [table]}))},
    )
    assert added.status_code == 201, added.text
    assert added.json()["pdfs"][0]["checked"] is True
    assert check()[0] == {"orders": 2, "costs": 1}

    # One file that can't be read doesn't make the others useless.
    server.put(bucket["bucket"], {"broken.parquet": b"no parquet"})
    found, source = check()
    assert found == {"orders": 2, "costs": 1}
    assert source.status == SourceStatus.READY
    assert "broken.parquet" in source.status_detail
    server.client.delete_object(Bucket=bucket["bucket"], Key="broken.parquet")

    # The storage goes away: the last copy stays, and the reason is shown.
    broken = {**bucket, "secret_key": "x", "endpoint": "http://127.0.0.1:9"}
    refused = api.put(f"{url}/s3", headers=admin, json=broken)
    assert refused.status_code == 400 and "can't be reached" in refused.text
    server.client.delete_objects(
        Bucket=bucket["bucket"],
        Delete={
            "Objects": [
                {"Key": k} for k in ("orders-1.csv", "orders-2.csv", "report.pdf")
            ]
        },
    )
    server.client.delete_bucket(Bucket=bucket["bucket"])
    found, source = check()
    assert found == {"orders": 2, "costs": 1}
    assert source.status == SourceStatus.ERROR
    assert "no bucket called" in source.status_detail

    # Another bucket, with the stored secret.
    other = server.bucket(f"o-{uuid4().hex[:12]}")
    server.put(other["bucket"], {"staff.csv": "name\nAsha\n"})
    change = {k: v for k, v in other.items() if k != "secret_key"}
    elsewhere = {**change, "endpoint": "http://elsewhere.example"}
    refused = api.put(f"{url}/s3", headers=admin, json=elsewhere)
    assert refused.status_code == 400 and "secret key for the new" in refused.text
    saved = api.put(f"{url}/s3", headers=admin, json=change)
    assert saved.status_code == 200, saved.text
    assert check()[0] == {"staff": 1}
    assert api.delete(url, headers=admin).status_code == 204


def test_what_is_refused(api, admin, analyst, server, bucket):
    def add(headers=admin, **changes):
        body = {"name": "lake", **bucket, **changes}
        return api.post("/api/sources/s3", headers=headers, json=body)

    assert add(analyst).status_code == 403
    for changes, why in (
        ({"folder": "nothing"}, "no CSV, Excel, Parquet or PDF files"),
        ({"bucket": "a/b"}, "Check the bucket"),
        ({"secret_key": ""}, "Enter the access key and the secret key"),
        ({"sign_in": "server"}, "own sign-in is for Amazon"),
    ):
        refused = add(**changes)
        assert refused.status_code == 400 and why in refused.text, refused.text
        assert "test-secret" not in refused.text
    assert all(
        s["name"] != "lake" for s in api.get("/api/sources", headers=admin).json()
    )
