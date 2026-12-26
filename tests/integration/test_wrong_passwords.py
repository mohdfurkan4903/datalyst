"""Whoever keeps guessing a password is stopped, and not the person whose it is."""

import pytest

from tests.integration.conftest import ANALYST_PASSWORD

pytestmark = pytest.mark.integration

RIGHT = {"email": "analyst@example.com", "password": ANALYST_PASSWORD}
WRONG = {**RIGHT, "password": "wrong-password"}
NOBODY = {**WRONG, "email": "nobody-here@example.com"}


def sign_in(api, sent, address):
    headers = {"X-Forwarded-For": address}
    return api.post("/api/auth/login", json=sent, headers=headers)


def is_locked(answer) -> bool:
    return "Too many wrong passwords" in answer.text


@pytest.mark.parametrize("email", [WRONG, NOBODY])
def test_only_the_address_that_guesses_is_locked(api, email):
    for _ in range(10):
        assert not is_locked(sign_in(api, email, "203.0.113.5"))
    assert is_locked(sign_in(api, email, "203.0.113.5"))
    assert not is_locked(sign_in(api, email, "198.51.100.7"))


def test_the_person_signs_in_and_the_guesser_stays_locked(api):
    for _ in range(10):
        sign_in(api, WRONG, "203.0.113.5")
    assert sign_in(api, RIGHT, "198.51.100.7").status_code == 200
    assert is_locked(sign_in(api, RIGHT, "203.0.113.5"))


@pytest.mark.parametrize("email", [WRONG, NOBODY])
def test_many_addresses_together_lock_the_account_for_all(api, email):
    for number in range(50):
        assert not is_locked(sign_in(api, email, f"203.0.113.{number // 9}"))
    assert is_locked(sign_in(api, email, "198.51.100.7"))


def test_an_address_the_caller_wrote_does_not_count(api):
    for number in range(10):
        sign_in(api, WRONG, f"192.0.2.{number}, 203.0.113.5")
    assert is_locked(sign_in(api, WRONG, "192.0.2.99, 203.0.113.5"))


def test_a_new_password_unlocks_every_address(api, admin):
    for _ in range(10):
        sign_in(api, WRONG, "203.0.113.5")
    people = api.get("/api/users", headers=admin).json()
    person = next(each["id"] for each in people if each["email"] == RIGHT["email"])
    new = {"password": "another-long-pass"}
    changed = api.patch(f"/api/users/{person}", headers=admin, json=new)
    assert changed.status_code == 200, changed.text
    assert sign_in(api, {**RIGHT, **new}, "203.0.113.5").status_code == 200
