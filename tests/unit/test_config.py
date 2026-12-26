from io import StringIO

import pytest
from dotenv import dotenv_values

from datalyst.config import (
    HIDDEN,
    OPTIONS,
    Settings,
    Source,
    export_env,
    export_ini,
    option,
    resolve,
)
from datalyst.config.boot import BootSettings
from datalyst.core.exceptions import ConfigurationError


def test_every_option_maps_to_a_setting():
    assert {item.field for item in OPTIONS} == set(Settings.model_fields)
    assert option("llm.api_key").env_var == "DATALYST__LLM__API_KEY"
    assert option("llm.api_key").secret
    assert option("sync.batch_size").type == "integer"
    assert option("describe.enabled").type == "boolean"


def test_unknown_option_is_rejected():
    with pytest.raises(ConfigurationError, match="Unknown setting"):
        option("llm.colour")


def test_environment_wins_over_metastore_over_default():
    resolved = resolve(
        {"llm.provider": "groq", "llm.model": "stored-model"},
        {"DATALYST__LLM__MODEL": "env-model", "DATALYST__SYNC__BATCH_SIZE": "50"},
    )

    assert resolved.settings.llm_provider == "groq"
    assert resolved.settings.llm_model == "env-model"
    assert resolved.settings.sync_batch_size == 50
    assert resolved.sources["llm.provider"] == Source.METASTORE
    assert resolved.sources["llm.model"] == Source.ENVIRONMENT
    assert resolved.sources["llm.temperature"] == Source.DEFAULT


def test_blank_environment_variable_clears_an_optional_value():
    resolved = resolve({"llm.base_url": "http://x"}, {"DATALYST__LLM__BASE_URL": ""})
    assert resolved.settings.llm_base_url is None


def test_invalid_values_name_the_option():
    with pytest.raises(ConfigurationError, match="sync.batch_size"):
        resolve({"sync.batch_size": 0}, {})


def test_ini_export_hides_secrets_and_shows_sources():
    resolved = resolve({"llm.api_key": "sk-secret", "llm.provider": "groq"}, {})

    text = export_ini(resolved, include_sources=True)

    assert "sk-secret" not in text
    assert f"api_key = {HIDDEN}" in text
    assert "provider = groq # source: metastore" in text
    assert "[retrieval]" in text
    assert "# Environment variable: DATALYST__LLM__MODEL" in text


def test_ini_export_of_one_section():
    text = export_ini(resolve({}, {}), section="sync", include_descriptions=False)
    assert text.startswith("[sync]\nbatch_size = 200\n")
    assert "[llm]" not in text
    with pytest.raises(ConfigurationError, match="Unknown section"):
        export_ini(resolve({}, {}), section="nope")


def test_env_export_lists_only_changed_options():
    resolved = resolve({"llm.provider": "groq", "llm.api_key": "sk-secret"}, {})

    text = export_env(resolved)

    assert "DATALYST__LLM__PROVIDER=groq" in text
    assert "sk-secret" not in text
    assert "# DATALYST__LLM__API_KEY=" in text
    assert "DATALYST__SYNC__BATCH_SIZE" not in text


@pytest.mark.parametrize("prompt", ["Be brief", "it's #1", "two\nlines", "$5 \\n"])
def test_env_export_can_be_read_back(prompt):
    resolved = resolve({"voice.model": prompt}, {})
    values = dotenv_values(stream=StringIO(export_env(resolved)))
    assert values == {"DATALYST__VOICE__MODEL": prompt}


@pytest.mark.parametrize(
    ("address", "shown"),
    [
        ("postgresql://ann:s3cret@db/app", "postgresql://ann:***@db/app"),
        ("postgresql://ann@db/app", "postgresql://ann@db/app"),
        ("postgresql://ann:s3cret@[db/app", HIDDEN),
        ("postgresql://ann:s3cret/x@db/app", HIDDEN),
        ("postgresql://db/app?password=s3cret", HIDDEN),
        ("host=db password=s3cret", HIDDEN),
    ],
)
def test_ini_export_never_shows_the_metastore_password(address, shown):
    boot = BootSettings(metastore_url=address)
    text = export_ini(resolve({}, {}), section="core", boot=boot)
    assert f"metastore_url = {shown}\n" in text


@pytest.mark.parametrize(
    ("values", "problem"),
    [
        ({"auth.token_minutes": 10**12}, "auth.token_minutes: enter 525,600 or less"),
        ({"files.max_upload_mb": 2**31}, "files.max_upload_mb: enter 100,000 or less"),
        ({"tracing.keep_days": 10**9}, "tracing.keep_days"),
        ({"sync.profile_max_age_hours": 1e300}, "sync.profile_max_age_hours"),
        ({"query.pool_min_size": 6}, "cannot be more"),
        ({"query.pool_min_size": 3, "query.pool_max_size": 2}, "cannot be more"),
        ({"llm.base_url": "not a url"}, "llm.base_url: enter a full address"),
        ({"voice.base_url": "localhost:8000/v1"}, "voice.base_url"),
        ({"embeddings.base_url": "http://"}, "embeddings.base_url"),
        ({"describe.base_url": "http://[bad/v1"}, "describe.base_url"),
    ],
)
def test_values_that_would_break_datalyst_are_refused(values, problem):
    from datalyst.config import check_entered

    settings = resolve(values, {}).settings  # still loads, so an old value can stay
    with pytest.raises(ConfigurationError, match=problem):
        check_entered(settings, values)
    check_entered(settings, ["agent.max_attempts"])  # other options can be saved


def test_sensible_values_are_accepted():
    from datalyst.config import check_entered

    values = {
        "auth.token_minutes": 525_600,
        "query.pool_min_size": 5,
        "llm.base_url": "http://localhost:11434",
        "voice.base_url": "https://[::1]:8443/v1",
    }
    check_entered(resolve(values, {}).settings, values)


def test_huge_durations_already_stored_do_not_overflow():
    from datetime import UTC, datetime

    from datalyst.bootstrap.durations import LONGEST, limited_duration

    assert limited_duration(minutes=480).total_seconds() == 480 * 60
    for amount in ({"minutes": 10**12}, {"days": 10**9}, {"hours": 1e300}):
        assert limited_duration(**amount) == LONGEST
    assert datetime.now(UTC) + LONGEST


def test_the_command_reads_dotenv_but_the_environment_wins(tmp_path, monkeypatch):
    """The secret key and pinned options in ``.env`` must count without Docker."""
    import os

    from datalyst import cli

    (tmp_path / ".env").write_text(
        "DATALYST_SECRET_KEY=from-the-file\nDATALYST__LLM__MODEL=from-the-file\n"
    )
    monkeypatch.chdir(tmp_path)
    # Set first, so monkeypatch removes what load_dotenv adds.
    monkeypatch.setenv("DATALYST_SECRET_KEY", "x")
    monkeypatch.delenv("DATALYST_SECRET_KEY")
    monkeypatch.setenv("DATALYST__LLM__MODEL", "from-outside")
    seen = {}
    monkeypatch.setattr(cli, "app", lambda: seen.update(os.environ))

    cli.main()

    assert seen["DATALYST_SECRET_KEY"] == "from-the-file"
    assert seen["DATALYST__LLM__MODEL"] == "from-outside"
