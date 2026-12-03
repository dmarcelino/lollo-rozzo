from __future__ import annotations

import pytest

from lollo_outlook.config import ConfigError, Settings

ENV = {
    "CF_ACCESS_TEAM_DOMAIN": "team1",
    "CF_ACCESS_AUD": "aud1",
    "ALLOWED_USERS": "alfred@gmail.com",
    "PUBLIC_ORIGIN": "https://alfred-lollo.example.com",
    "OUTLOOK_SECRET": "x" * 64,
}


def test_the_issuer_defaults_to_the_team_domains() -> None:
    assert Settings.from_env(ENV).issuer == "https://team1.cloudflareaccess.com"
    assert Settings.from_env({**ENV, "CF_ACCESS_ISSUER": " "}).issuer == "https://team1.cloudflareaccess.com"


def test_an_explicit_issuer_is_kept() -> None:
    env = {**ENV, "CF_ACCESS_ISSUER": "https://issuer.example.com"}
    assert Settings.from_env(env).issuer == "https://issuer.example.com"


@pytest.mark.parametrize("key", ["CF_ACCESS_TEAM_DOMAIN", "CF_ACCESS_AUD", "ALLOWED_USERS", "PUBLIC_ORIGIN", "OUTLOOK_SECRET"])
def test_a_missing_setting_is_refused(key: str) -> None:
    env = {k: v for k, v in ENV.items() if k != key}
    with pytest.raises(ConfigError):
        Settings.from_env(env)
