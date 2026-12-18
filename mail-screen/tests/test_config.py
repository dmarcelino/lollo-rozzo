"""Settings from the environment compose/mail-screen.yml passes in."""

import pytest

from lollo_mail_screen.config import DEFAULT_DAILY_CAP, ConfigError, Settings

TOKEN = "5a" * 32


def test_only_the_tokens_set_starts_without_a_model():
    s = Settings.from_env({"SCREEN_TOKEN_GMAIL_TRIGGERS": TOKEN})
    assert s.tokens == {"gmail-triggers": TOKEN}
    assert s.model_configured is False and s.url == "" and s.daily_cap == DEFAULT_DAILY_CAP


def test_the_model_settings():
    s = Settings.from_env(
        {
            "SCREEN_TOKEN_GMAIL_TRIGGERS": TOKEN,
            "MAIL_SCREEN_URL": "http://host.docker.internal:8000/v1/",
            "MAIL_SCREEN_MODEL": "local-model",
            "MAIL_SCREEN_API_KEY": " sk-1 ",
            "MAIL_SCREEN_DAILY_CAP": "20",
        }
    )
    assert s.url == "http://host.docker.internal:8000/v1" and s.model == "local-model"
    assert s.api_key == "sk-1" and s.daily_cap == 20 and s.model_configured
    assert "sk-1" not in repr(s) and TOKEN not in repr(s)


def test_a_url_without_a_model_is_not_configured():
    assert not Settings.from_env({"MAIL_SCREEN_URL": "https://models.example.com/v1"}).model_configured


def test_empty_tokens_mean_that_caller_cannot_call():
    assert Settings.from_env({"SCREEN_TOKEN_GMAIL_TRIGGERS": ""}).tokens == {}


@pytest.mark.parametrize(
    "env",
    [
        {"SCREEN_TOKEN_GMAIL_TRIGGERS": TOKEN.upper()},
        {"SCREEN_TOKEN_GMAIL_TRIGGERS": TOKEN[:-1]},
        {"SCREEN_TOKEN_GMAIL_TRIGGERS": TOKEN, "SCREEN_TOKEN_OUTLOOK": TOKEN},
        {"SCREEN_TOKEN_MAIL_SCREEN": TOKEN},
        {"SCREEN_TOKEN_9X": TOKEN},
        {"MAIL_SCREEN_URL": "ftp://models.example.com"},
        {"MAIL_SCREEN_URL": "http://user:sk-secret@models.example.com/v1"},
        {"MAIL_SCREEN_URL": "https://models.example.com/v1?key=sk-secret"},
        {"MAIL_SCREEN_URL": "models.example.com"},
        {"MAIL_SCREEN_MODEL": "two words"},
        {"MAIL_SCREEN_MODEL": "m" * 201},
        {"MAIL_SCREEN_API_KEY": "sk 1"},
        {"MAIL_SCREEN_DAILY_CAP": "-1"},
        {"MAIL_SCREEN_DAILY_CAP": "lots"},
        {"MAIL_SCREEN_DAILY_CAP": "10000001"},
    ],
)
def test_a_malformed_setting_stops_the_service(env):
    with pytest.raises(ConfigError) as e:
        Settings.from_env(env)
    assert "sk-secret" not in str(e.value)
