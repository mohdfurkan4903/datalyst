"""PDFs over the API: read, checked by a person, and only then added."""

import json

import pytest

from datalyst.pdf.ai_model.picture_reading import grids_from_answer
from tests import pdf_samples as samples

pytestmark = pytest.mark.integration


def send(api, headers, path, content, **fields):
    return api.post(
        f"/api/pdf/{path}",
        headers=headers,
        data=fields,
        files={"file": ("report.pdf", content, "application/pdf")},
    )


def test_a_user_reads_checks_and_adds_a_pdf(api, analyst, other):
    before = api.get("/api/sources", headers=analyst).json()
    reading = send(api, analyst, "tables", samples.drawn())
    assert reading.status_code == 200, reading.text
    [table] = reading.json()["tables"]
    assert table["columns"] == ["region", "units", "revenue"]
    assert api.get("/api/sources", headers=analyst).json() == before

    table["rows"][0][1] = "1,250"  # corrected by the person
    added = api.post(
        "/api/sources/personal/files",
        headers=analyst,
        files=[("files", ("report.pdf.json", json.dumps({"tables": [table]})))],
    )
    assert added.status_code == 201, added.text
    source = added.json()["source"]["id"]
    rows = api.post(
        f"/api/sources/{source}/query",
        headers=analyst,
        json={"sql": "SELECT sum(units), sum(revenue) FROM report"},
    ).json()["rows"]
    assert rows == [[3630, 81149.75]]
    assert (
        api.post(
            f"/api/sources/{source}/query",
            headers=other,
            json={"sql": "SELECT * FROM report"},
        ).status_code
        == 403
    )


def test_a_page_is_shown_as_a_picture(api, analyst):
    page = send(api, analyst, "page", samples.drawn(), page="1")
    assert page.status_code == 200
    assert page.headers["content-type"] == "image/jpeg"
    assert send(api, analyst, "page", samples.drawn(), page="9").status_code == 400


def test_who_may_read_pdfs(api, admin, analyst):
    assert send(api, {}, "tables", samples.drawn()).status_code == 401
    api.put(
        "/api/settings", headers=admin, json={"values": {"files.user_uploads": False}}
    )
    for path in ("tables", "page"):
        assert send(api, analyst, path, samples.drawn()).status_code == 403
    assert send(api, admin, "tables", samples.drawn()).status_code == 200


@pytest.mark.parametrize("allowed", [False, True])
def test_pictures_leave_only_when_an_admin_allows_it(
    api, admin, analyst, monkeypatch, allowed
):
    sent = []

    def fake(model, picture, page):
        sent.append(page)
        return grids_from_answer([{"columns": ["A", "B"], "rows": [["x", "1"]]}], page)

    monkeypatch.setattr("datalyst.api.routers.pdf.read_picture", fake)
    monkeypatch.setattr("datalyst.api.routers.pdf.create_chat_model", lambda s: None)
    values = {"files.read_scans": allowed}
    api.put("/api/settings", headers=admin, json={"values": values})
    assert api.get("/api/auth/me", headers=analyst).json()["read_scans"] is allowed
    scan = samples.scanned(samples.statement())
    reading = send(api, analyst, "tables", scan).json()
    assert sent == ([1] if allowed else [])
    assert len(reading["tables"]) == 1 and reading["notes"] == []
    # Read on this server instead.
    assert (reading["tables"][0]["columns"] != ["a", "b"]) is not allowed

    # What may be sent of this data counts too, whatever the admin allows.
    sent.clear()
    strict = send(api, analyst, "tables", scan, llm_data_policy="names").json()
    assert sent == [] and strict["tables"][0]["columns"] != ["a", "b"]
