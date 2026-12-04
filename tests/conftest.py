"""Shared fixtures: a fake Keitaro reached through an httpx transport, and the app under test."""

import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fake_keitaro import API_KEY, FakeKeitaro, create_fake_keitaro
from fastapi.testclient import TestClient

from adrobot import catalog
from adrobot.api import create_app
from adrobot.config import Settings
from adrobot.db import make_engine
from adrobot.models import Base

KEITARO_URL = "http://kt-fake.test"
# The app answers only its own hosts and takes only JSON POSTs (the CSRF guard). The browser
# client sends Content-Type: application/json on every POST; the test client on every request.
BASE_URL = "http://127.0.0.1"
JSON_HEADERS = {"Content-Type": "application/json"}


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


class SlowTransport(FakeKeitaroTransport):
    """The fake Keitaro answering after a pause, like a remote tracker with a big catalog."""

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        time.sleep(0.3)
        return super().handle_request(request)


class FakeClock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC).replace(tzinfo=None)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--live",
        action="store_true",
        help="run the tests marked live: they call the Keitaro from .env, which logs every call",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip live tests unless ``--live`` is given, whatever ``-m`` selects."""
    if config.getoption("--live"):
        return
    skip = pytest.mark.skip(reason="calls the real Keitaro from .env; run with --live")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)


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


@pytest.fixture(autouse=True)
def no_catalog_failure_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    """The catalog remembers a failed GET /offers process-wide; start every test without one."""
    monkeypatch.setattr(catalog, "_last_failure", None)


@pytest.fixture
def kt() -> FakeKeitaro:
    return FakeKeitaro()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


AppFactory = Callable[..., TestClient]


@pytest.fixture
def make_client(tmp_path: Path, kt: FakeKeitaro, clock: FakeClock) -> Iterator[AppFactory]:
    """Start the app with ``make_settings(tmp_path, **overrides)`` against the fake Keitaro,
    or against ``transport`` when one is given."""
    with ExitStack() as stack:

        def make(transport: httpx.BaseTransport | None = None, **overrides: object) -> TestClient:
            settings = make_settings(tmp_path, **overrides)
            create_schema(settings)
            transport = transport or FakeKeitaroTransport(kt)
            app = create_app(settings, keitaro_transport=transport, clock=clock)
            return stack.enter_context(TestClient(app, base_url=BASE_URL, headers=JSON_HEADERS))

        yield make


@pytest.fixture
def client(make_client: AppFactory) -> TestClient:
    return make_client()
