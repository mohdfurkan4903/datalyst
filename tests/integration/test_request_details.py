"""What the log says about a request, and what stays when only a part is sent."""

import logging

import pytest

pytestmark = pytest.mark.integration


def lines(caplog, path):
    return [line for line in caplog.messages if path in line]


def test_a_refused_request_says_who_and_why(api, analyst, caplog):
    caplog.set_level(logging.INFO, logger="datalyst.api")
    refused = api.get("/api/users", headers=analyst)
    assert refused.status_code == 403
    (line,) = lines(caplog, "GET /api/users 403")
    error = refused.json()["error"]
    assert error["message"] in line and f"id={error['reference']}" in line
    assert " user=" in line


def test_a_request_that_worked_has_no_reason(api, admin, caplog):
    caplog.set_level(logging.INFO, logger="datalyst.api")
    assert api.get("/api/users", headers=admin).status_code == 200
    (line,) = lines(caplog, "GET /api/users 200")
    assert " user=" in line and "refused" not in line


def test_a_token_needs_a_name_that_can_be_shown(api, admin):
    sent = api.post("/api/tokens", headers=admin, json={"name": "\x00", "days": 5})
    assert sent.status_code == 400, sent.text


def test_feedback_that_is_not_sent_stays(api, admin, metastore):
    with metastore.pool.connection() as conn:
        entry = conn.execute(
            "INSERT INTO query_history (user_id, question, status)"
            " SELECT id, 'How many?', 'success' FROM users ORDER BY id LIMIT 1"
            " RETURNING id"
        ).fetchone()["id"]

    def send(**feedback):
        path = f"/api/history/{entry}/feedback"
        assert api.post(path, headers=admin, json=feedback).status_code == 204
        kept = metastore.history.get(entry)
        return kept.feedback, kept.feedback_note

    assert send(value=-1, note="Counts returns") == (-1, "Counts returns")
    assert send(value=1) == (1, "Counts returns")
    assert send() == (1, "Counts returns")
    assert send(note=None) == (1, None)
