import pytest

from datalyst.core.exceptions import ConfigurationError
from datalyst.security.secrets import (
    KEY_VARIABLE,
    PREFIX,
    PREVIOUS_KEYS_VARIABLE,
    SecretBox,
    is_encrypted,
)

KEY = "a-long-enough-secret-key"
OLD = "the-previous-secret-key"


def test_encrypts_and_decrypts():
    box = SecretBox((KEY,))
    sealed = box.encrypt("postgresql://u:p@h/db")
    assert sealed.startswith(PREFIX) and "p@h" not in sealed
    assert is_encrypted(sealed)
    assert box.decrypt(sealed) == "postgresql://u:p@h/db"


def test_each_encryption_differs():
    box = SecretBox((KEY,))
    assert box.encrypt("same") != box.encrypt("same")


def test_encrypting_twice_does_nothing():
    box = SecretBox((KEY,))
    sealed = box.encrypt("x")
    assert box.encrypt(sealed) == sealed


def test_without_a_key_values_stay_plain():
    box = SecretBox()
    assert not box.enabled
    assert box.encrypt("x") == "x"
    assert box.decrypt("x") == "x"
    assert not box.needs_rewrite("x")


def test_plain_values_are_read_with_a_key_too():
    # Stored before the key was set; rewritten by ``datalyst migrate``.
    box = SecretBox((KEY,))
    assert box.decrypt("plain") == "plain"
    assert box.needs_rewrite("plain")


def test_encrypted_value_without_a_key_says_what_is_missing():
    sealed = SecretBox((KEY,)).encrypt("x")
    with pytest.raises(ConfigurationError, match=KEY_VARIABLE):
        SecretBox().decrypt(sealed)


def test_wrong_key_says_to_list_old_keys():
    sealed = SecretBox((OLD,)).encrypt("x")
    with pytest.raises(ConfigurationError, match=PREVIOUS_KEYS_VARIABLE):
        SecretBox((KEY,)).decrypt(sealed)


def test_rotation_reads_old_and_rewrites_with_the_new_key():
    sealed = SecretBox((OLD,)).encrypt("x")
    box = SecretBox((KEY, OLD))
    assert box.decrypt(sealed) == "x"
    assert box.needs_rewrite(sealed)
    rewritten = box.rewrite(sealed)
    assert SecretBox((KEY,)).decrypt(rewritten) == "x"
    assert not box.needs_rewrite(rewritten)


def test_from_env(monkeypatch):
    monkeypatch.delenv(KEY_VARIABLE, raising=False)
    monkeypatch.delenv(PREVIOUS_KEYS_VARIABLE, raising=False)
    assert not SecretBox.from_env().enabled

    monkeypatch.setenv(KEY_VARIABLE, KEY)
    monkeypatch.setenv(PREVIOUS_KEYS_VARIABLE, f" {OLD} , ")
    box = SecretBox.from_env()
    assert box.decrypt(SecretBox((OLD,)).encrypt("x")) == "x"


def test_from_env_refuses_a_short_key(monkeypatch):
    monkeypatch.setenv(KEY_VARIABLE, "short")
    with pytest.raises(ConfigurationError, match="16"):
        SecretBox.from_env()


def test_from_env_refuses_old_keys_without_a_current_one(monkeypatch):
    monkeypatch.delenv(KEY_VARIABLE, raising=False)
    monkeypatch.setenv(PREVIOUS_KEYS_VARIABLE, OLD)
    with pytest.raises(ConfigurationError, match=KEY_VARIABLE):
        SecretBox.from_env()
