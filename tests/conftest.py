"""Shared fixtures: a fake Keitaro reached through an httpx transport, and the app under test."""

from collections.abc import Callable, Iterator
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fake_keitaro import API_KEY, FakeKeitaro, create_fake_keitaro
from fastapi.testclient import TestClient

from adrobot.api import create_app
from adrobot.config import Settings
from adrobot.db import make_engine
from adrobot.models import Base

KEITARO_URL = "http://kt-fake.test"


class FakeKeitaroTransport(httpx.BaseTransport):
    """Sends httpx requests to an in-process ASGI app (the fake Keitaro)."""

    def __init__(self, kt: FakeKeitaro) -> None:
        self._client = TestClient(create_fake_keitaro(kt))

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = self._client.request(
            request.method, str(request.url), headers=dict(request.headers), content=request.read()
        )
        return httpx.Response(
            response.status_code, headers=dict(response.headers), content=response.content
        )

    def close(self) -> None:
        self._client.close()


class FakeClock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC).replace(tzinfo=None)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "keitaro_url": KEITARO_URL,
        "keitaro_api_key": API_KEY,
        "keitaro_domain": "kt-fake.test",
        "keitaro_group": "FORTESTS",
        "keitaro_source": "FORTESTS",
        "database_url": f"sqlite:///{(tmp_path / 'adrobot.db').as_posix()}",
        "frontend_dist": tmp_path / "no-dist",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


def create_schema(settings: Settings) -> None:
    engine = make_engine(settings.database_url)
    Base.metadata.create_all(engine)
    engine.dispose()


@pytest.fixture
def kt() -> FakeKeitaro:
    return FakeKeitaro()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


AppFactory = Callable[..., TestClient]


@pytest.fixture
def make_client(tmp_path: Path, kt: FakeKeitaro, clock: FakeClock) -> Iterator[AppFactory]:
    """Start the app with ``make_settings(tmp_path, **overrides)`` against the fake Keitaro."""
    with ExitStack() as stack:

        def make(**overrides: object) -> TestClient:
            settings = make_settings(tmp_path, **overrides)
            create_schema(settings)
            app = create_app(settings, keitaro_transport=FakeKeitaroTransport(kt), clock=clock)
            return stack.enter_context(TestClient(app))

        yield make


@pytest.fixture
def client(make_client: AppFactory) -> TestClient:
    return make_client()
