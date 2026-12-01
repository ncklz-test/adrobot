"""The `adrobot` console script runs uvicorn on HOST:PORT."""

from typing import Any

import pytest
from fastapi import FastAPI

from adrobot import __main__ as entry


def test_main_runs_the_app_on_host_and_port(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[Any, dict[str, Any]]] = []
    monkeypatch.setenv("HOST", "127.0.0.2")
    monkeypatch.setenv("PORT", "8123")
    monkeypatch.setenv("KEITARO_URL", "")
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    monkeypatch.setattr(entry.uvicorn, "run", lambda app, **kw: calls.append((app, kw)))

    entry.main()

    [(app, options)] = calls
    assert isinstance(app, FastAPI)
    assert options == {"host": "127.0.0.2", "port": 8123}
