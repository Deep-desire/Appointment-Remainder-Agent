import pytest

from app.core.config import (
    REQUIRED_FOR_REAL_SERVICES,
    ConfigError,
    Settings,
    load_settings,
)

SECRET = "s" * 40


def real_environment(monkeypatch: pytest.MonkeyPatch, **changes: str) -> None:
    values = {name: "value" for name in REQUIRED_FOR_REAL_SERVICES}
    values.update(APP_ENV="dev", APP_SECRET=SECRET, PUBLIC_BASE_URL="https://example.test")
    values.update(changes)
    for name, value in values.items():
        monkeypatch.setenv(name, value)


def test_mock_mode_needs_only_app_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "dev")
    monkeypatch.setenv("MOCK_MODE", "true")
    settings = load_settings()
    assert settings.dev_login_enabled
    assert settings.default_timezone == "Asia/Kolkata"


def test_app_env_has_no_default() -> None:
    with pytest.raises(ConfigError, match="APP_ENV"):
        load_settings()


def test_real_mode_names_every_missing_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "dev")
    with pytest.raises(ConfigError) as caught:
        load_settings()
    for name in REQUIRED_FOR_REAL_SERVICES:
        assert name in str(caught.value)


def test_complete_real_environment_loads(monkeypatch: pytest.MonkeyPatch) -> None:
    real_environment(monkeypatch)
    assert not load_settings().dev_login_enabled


def test_empty_value_counts_as_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    real_environment(monkeypatch, DEEPGRAM_API_KEY="")
    with pytest.raises(ConfigError, match="DEEPGRAM_API_KEY"):
        load_settings()


@pytest.mark.parametrize("app_env", ["production", "Production", " PRODUCTION "])
def test_development_login_cannot_be_enabled_in_production(
    monkeypatch: pytest.MonkeyPatch, app_env: str
) -> None:
    real_environment(monkeypatch, APP_ENV=app_env, MOCK_MODE="true")
    with pytest.raises(ConfigError, match="MOCK_MODE must be false"):
        load_settings()


def test_unknown_app_env_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "prod")
    with pytest.raises(ConfigError, match="APP_ENV"):
        load_settings()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("APP_SECRET", "too-short-secret"),
        ("PUBLIC_BASE_URL", "http://insecure.example.test"),
        ("ALLOWED_TEST_NUMBERS", "98765"),
        ("DEFAULT_TIMEZONE", "Mars/Olympus"),
    ],
)
def test_bad_values_are_named_but_not_echoed(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    real_environment(monkeypatch, **{name: value})
    with pytest.raises(ConfigError) as caught:
        load_settings()
    assert name in str(caught.value)
    assert value not in str(caught.value)


def test_type_errors_do_not_echo_the_value(monkeypatch: pytest.MonkeyPatch) -> None:
    real_environment(monkeypatch, MOCK_MODE="not-a-bool-value")
    with pytest.raises(ConfigError) as caught:
        load_settings()
    assert "MOCK_MODE" in str(caught.value)
    assert "not-a-bool-value" not in str(caught.value)


def test_test_numbers_are_parsed(monkeypatch: pytest.MonkeyPatch) -> None:
    real_environment(monkeypatch, ALLOWED_TEST_NUMBERS="+919000000001, +919000000002,")
    assert load_settings().test_numbers == {"+919000000001", "+919000000002"}


def test_secrets_are_hidden_when_settings_are_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    real_environment(monkeypatch)
    settings = load_settings()
    assert SECRET not in repr(settings)
    assert SECRET in settings.secret_values()


def test_env_example_lists_every_setting() -> None:
    from pathlib import Path

    example = (Path(__file__).parents[2] / ".env.example").read_text(encoding="utf-8")
    lines = example.splitlines()
    names = {
        line.split("=")[0]: i for i, line in enumerate(lines) if "=" in line and line[0] != "#"
    }
    assert set(names) == {name.upper() for name in Settings.model_fields}
    for name, index in names.items():
        assert lines[index - 1].startswith("#"), f"{name} has no comment"


COSMOS = {"cosmos_endpoint": "https://example.invalid", "cosmos_key": "k", "cosmos_database": "d"}


def test_data_is_kept_in_memory_unless_cosmos_is_chosen() -> None:
    assert load_settings(app_env="dev", mock_mode=True).storage == "memory"
    assert load_settings(app_env="dev", mock_mode=True, storage="cosmos", **COSMOS)


def test_choosing_cosmos_names_the_missing_variables() -> None:
    with pytest.raises(ConfigError) as error:
        load_settings(app_env="dev", mock_mode=True, storage="cosmos")
    for name in ("COSMOS_ENDPOINT", "COSMOS_KEY", "COSMOS_DATABASE"):
        assert name in str(error.value)


def test_refuses_an_unknown_storage() -> None:
    with pytest.raises(ConfigError, match="STORAGE"):
        load_settings(app_env="dev", mock_mode=True, storage="excel")
