"""Settings from the environment and parsing of the geo field."""

from pathlib import Path

import pytest

from adrobot.config import Settings
from adrobot.geo import COUNTRY_CODES, parse_geo

ENV_NAMES = (
    "KEITARO_URL",
    "KEITARO_API_KEY",
    "KEITARO_DOMAIN",
    "KEITARO_GROUP",
    "KEITARO_SOURCE",
    "DATABASE_URL",
    "HOST",
    "PORT",
    "FRONTEND_DIST",
)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Settings read the process environment too: start every test without adrobot's variables."""
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)


def settings(**values: object) -> Settings:
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


@pytest.mark.parametrize(
    "raw",
    [
        "https://tracker.example.com",
        "https://tracker.example.com/",
        "https://tracker.example.com/admin",
        "https://tracker.example.com/admin/",
        "https://tracker.example.com/admin_api/v1",
        "https://tracker.example.com/admin_api/v1/",
        "  https://tracker.example.com/Admin_API/v1  ",
    ],
)
def test_rule1_keitaro_url_tail_is_cut(raw: str) -> None:
    s = settings(keitaro_url=raw, keitaro_api_key="k")
    assert s.keitaro_url == "https://tracker.example.com"
    assert s.keitaro_api_base == "https://tracker.example.com/admin_api/v1"
    assert s.keitaro_admin_url == "https://tracker.example.com/admin"


def test_rule4_defaults() -> None:
    s = settings()
    assert s.database_url == "sqlite:///./adrobot.db"
    assert s.host == "127.0.0.1"
    assert s.port == 8000
    assert s.frontend_dist == Path("./frontend/dist")


def test_rule6_keitaro_needs_both_url_and_key() -> None:
    assert not settings().keitaro_configured
    assert not settings(keitaro_url="https://t.example").keitaro_configured
    assert not settings(keitaro_api_key="k").keitaro_configured
    assert not settings(keitaro_url="https://t.example", keitaro_api_key="  ").keitaro_configured
    assert settings(keitaro_url="https://t.example", keitaro_api_key="k").keitaro_configured


def test_rule2_api_key_is_not_in_the_settings_repr() -> None:
    s = settings(keitaro_url="https://t.example", keitaro_api_key="very-secret-key")
    assert "very-secret-key" not in repr(s)
    assert "very-secret-key" not in str(s.model_dump())


def test_settings_read_environment_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KEITARO_URL", "https://env.example/admin/")
    monkeypatch.setenv("KEITARO_GROUP", "FORTESTS")
    monkeypatch.setenv("PORT", "9001")
    s = settings()
    assert s.keitaro_url == "https://env.example"
    assert s.keitaro_group == "FORTESTS"
    assert s.port == 9001


def test_rule7_geo_codes_are_split_uppercased_and_deduplicated() -> None:
    assert parse_geo("au") == ["AU"]
    assert parse_geo(" mx, au  AU,mx\tde ") == ["MX", "AU", "DE"]


def test_rule7_unknown_geo_code_is_named_in_the_error() -> None:
    with pytest.raises(ValueError, match="XX"):
        parse_geo("AU, XX")
    with pytest.raises(ValueError, match="UK, ZZ"):
        parse_geo("uk zz")


def test_rule7_empty_geo_is_an_error() -> None:
    with pytest.raises(ValueError, match="at least one"):
        parse_geo(" , ")


def test_geo_table_holds_every_iso_3166_alpha2_code() -> None:
    assert len(COUNTRY_CODES) == 249
    assert all(len(code) == 2 and code.isupper() for code in COUNTRY_CODES)
