"""Catalog lookups running at the same time share one ``GET /offers``."""

import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import pytest
from conftest import FakeClock, SlowTransport, create_schema, make_settings
from fake_keitaro import FakeKeitaro
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from adrobot import catalog
from adrobot.db import make_engine, make_session_factory
from adrobot.keitaro import KeitaroClient, make_http_client

Lookup = Callable[[Session, KeitaroClient, datetime], object]


@pytest.mark.parametrize(
    "lookup",
    [
        lambda session, client, now: catalog.find_active(session, client, 18001, now),
        lambda session, client, now: catalog.ensure_known(session, client, {18001, 99999}, now),
    ],
    ids=["find_active", "ensure_known"],
)
def test_rule6c_concurrent_lookups_on_a_cold_cache_fetch_the_catalog_once(
    tmp_path: Path, kt: FakeKeitaro, clock: FakeClock, lookup: Lookup
) -> None:
    settings = make_settings(tmp_path)
    create_schema(settings)
    engine = make_engine(settings.database_url)
    sessions = make_session_factory(engine)
    client = KeitaroClient(make_http_client(settings, SlowTransport(kt)))
    threads = 4
    start = threading.Barrier(threads)

    def run(_: int) -> None:
        with sessions() as session:
            start.wait()
            lookup(session, client, clock())
            time.sleep(0.1)  # the request goes on with its own work before it commits
            session.commit()

    try:
        with ThreadPoolExecutor(threads) as pool:
            list(pool.map(run, range(threads)))
    finally:
        client.close()
        engine.dispose()
    assert len(kt.calls("GET", "/offers")) == 1


def test_rule6c_a_failed_catalog_fetch_is_not_retried_during_the_backoff(
    client: TestClient, kt: FakeKeitaro, clock: FakeClock
) -> None:
    # Requests queued behind a timing-out GET /offers get its error at once instead of each
    # waiting for a timeout of their own.
    kt.fail_next("GET", "/offers", status=503, error="down")
    first = client.get("/api/offers", params={"q": "18001"})
    assert first.status_code == 502
    second = client.get("/api/offers", params={"q": "18001"})
    assert second.status_code == 502
    assert second.json() == first.json()
    assert len(kt.calls("GET", "/offers")) == 1

    clock.advance(catalog.FAILURE_BACKOFF.total_seconds())
    third = client.get("/api/offers", params={"q": "18001"})
    assert third.status_code == 200
    assert [offer["id"] for offer in third.json()] == [18001]
    assert len(kt.calls("GET", "/offers")) == 2
