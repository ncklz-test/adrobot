"""The FastAPI application: the `/api` routes of spec 001 and the built frontend at `/`."""

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from adrobot import catalog, creator, editor
from adrobot.config import Settings
from adrobot.db import make_engine, make_session_factory
from adrobot.errors import ConflictError, FieldError, NotFoundError
from adrobot.keitaro import (
    KeitaroClient,
    KeitaroError,
    KeitaroNotConfiguredError,
    make_http_client,
)

JSON = dict[str, Any]


class CampaignIn(BaseModel):
    name: str
    geo: str
    offer_id: int


class OfferIn(BaseModel):
    offer_id: int


class PinIn(BaseModel):
    pinned: bool


def _session(request: Request) -> Iterator[Session]:
    with request.app.state.sessions() as session:
        yield session


def _keitaro_or_none(request: Request) -> KeitaroClient | None:
    return request.app.state.keitaro


def _keitaro(request: Request) -> KeitaroClient:
    client = request.app.state.keitaro
    if client is None:
        raise KeitaroNotConfiguredError
    return client


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _now(request: Request) -> datetime:
    return request.app.state.clock()


SessionDep = Annotated[Session, Depends(_session)]
KeitaroDep = Annotated[KeitaroClient, Depends(_keitaro)]
MaybeKeitaroDep = Annotated[KeitaroClient | None, Depends(_keitaro_or_none)]
SettingsDep = Annotated[Settings, Depends(_settings)]
NowDep = Annotated[datetime, Depends(_now)]

router = APIRouter(prefix="/api")


@router.get("/health")
def health() -> JSON:
    return {"status": "ok"}


@router.get("/config")
def config(settings: SettingsDep) -> JSON:
    return {
        "keitaro_configured": settings.keitaro_configured,
        "keitaro_admin_url": settings.keitaro_admin_url,
    }


@router.get("/offers")
def search_offers(session: SessionDep, client: KeitaroDep, now: NowDep, q: str = "") -> list[JSON]:
    return [
        {"id": offer.id, "name": offer.name} for offer in catalog.search(session, client, q, now)
    ]


@router.get("/campaigns")
def list_campaigns(client: KeitaroDep) -> list[JSON]:
    return [
        {
            "id": item["id"],
            "name": str(item.get("name") or ""),
            "alias": str(item.get("alias") or ""),
        }
        for item in client.list_campaigns()
        if isinstance(item.get("id"), int)
    ]


@router.post("/campaigns", status_code=201)
def create_campaign(
    body: CampaignIn,
    session: SessionDep,
    client: KeitaroDep,
    settings: SettingsDep,
    now: NowDep,
) -> JSON:
    created = creator.create_campaign(
        session, client, settings, now, name=body.name, geo=body.geo, offer_id=body.offer_id
    )
    session.commit()
    campaign = created.campaign
    return {
        "id": campaign.id,
        "name": campaign.name,
        "alias": campaign.alias,
        "url": created.url,
        "streams": [editor.stream_state(stream) for stream in campaign.streams],
    }


@router.get("/campaigns/{campaign_id}")
def get_campaign(campaign_id: int, session: SessionDep, settings: SettingsDep) -> JSON:
    campaign = editor.get_campaign(session, campaign_id)
    return editor.campaign_state(campaign, settings.keitaro_admin_url)


@router.post("/campaigns/{campaign_id}/fetch")
def fetch_campaign(
    campaign_id: int, session: SessionDep, client: KeitaroDep, settings: SettingsDep, now: NowDep
) -> JSON:
    campaign = editor.fetch_campaign(session, client, campaign_id, now)
    session.commit()
    return editor.campaign_state(campaign, settings.keitaro_admin_url)


@router.post("/streams/{stream_id}/offers")
def add_offer(
    stream_id: int, body: OfferIn, session: SessionDep, client: MaybeKeitaroDep, now: NowDep
) -> JSON:
    stream = editor.add_offer(session, client, stream_id, body.offer_id, now)
    session.commit()
    return editor.stream_state(stream)


@router.post("/streams/{stream_id}/offers/{offer_id}/remove")
def remove_offer(stream_id: int, offer_id: int, session: SessionDep) -> JSON:
    stream = editor.remove_offer(session, stream_id, offer_id)
    session.commit()
    return editor.stream_state(stream)


@router.post("/streams/{stream_id}/offers/{offer_id}/restore")
def restore_offer(stream_id: int, offer_id: int, session: SessionDep) -> JSON:
    stream = editor.restore_offer(session, stream_id, offer_id)
    session.commit()
    return editor.stream_state(stream)


@router.post("/streams/{stream_id}/offers/{offer_id}/pin")
def pin_offer(stream_id: int, offer_id: int, body: PinIn, session: SessionDep) -> JSON:
    stream = editor.pin_offer(session, stream_id, offer_id, body.pinned)
    session.commit()
    return editor.stream_state(stream)


@router.post("/streams/{stream_id}/push")
def push_stream(stream_id: int, session: SessionDep, client: KeitaroDep) -> JSON:
    stream = editor.push_stream(session, client, stream_id)
    session.commit()
    return editor.stream_state(stream)


@router.post("/streams/{stream_id}/cancel")
def cancel_stream(stream_id: int, session: SessionDep) -> JSON:
    stream = editor.cancel_stream(session, stream_id)
    session.commit()
    return editor.stream_state(stream)


def _detail(status: int, message: str) -> JSONResponse:
    return JSONResponse({"detail": message}, status_code=status)


def _add_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(KeitaroError)
    async def keitaro_error(_request: Request, exc: KeitaroError) -> JSONResponse:
        return _detail(502, exc.message)

    @app.exception_handler(KeitaroNotConfiguredError)
    async def not_configured(_request: Request, exc: KeitaroNotConfiguredError) -> JSONResponse:
        return _detail(503, str(exc))

    @app.exception_handler(NotFoundError)
    async def not_found(_request: Request, exc: NotFoundError) -> JSONResponse:
        return _detail(404, str(exc))

    @app.exception_handler(ConflictError)
    async def conflict(_request: Request, exc: ConflictError) -> JSONResponse:
        return _detail(409, str(exc))

    @app.exception_handler(FieldError)
    async def field_error(_request: Request, exc: FieldError) -> JSONResponse:
        # The shape of FastAPI's own validation errors, so the frontend reads both alike.
        errors = [
            {"type": "value_error", "loc": ["body", field], "msg": message}
            for field, message in exc.errors.items()
        ]
        return JSONResponse({"detail": errors}, status_code=422)


def _serve_frontend(app: FastAPI, dist: Path) -> None:
    """Serve the built SPA: files under ``dist``, ``index.html`` for every other non-API path."""
    root = dist.resolve()
    index = root / "index.html"

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        candidate = (root / path).resolve()
        if path and candidate.is_relative_to(root) and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(index)


def create_app(
    settings: Settings | None = None,
    keitaro_transport: httpx.BaseTransport | None = None,
    clock: catalog.Clock | None = None,
) -> FastAPI:
    """Build the app. Tests pass ``keitaro_transport`` (a fake Keitaro) and ``clock``."""
    settings = settings or Settings()
    engine = make_engine(settings.database_url)
    keitaro = (
        KeitaroClient(make_http_client(settings, keitaro_transport))
        if settings.keitaro_configured
        else None
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        if keitaro is not None:
            keitaro.close()
        engine.dispose()

    app = FastAPI(title="adrobot", lifespan=lifespan)
    app.state.settings = settings
    app.state.sessions = make_session_factory(engine)
    app.state.keitaro = keitaro
    app.state.clock = clock or catalog.utcnow
    _add_error_handlers(app)
    app.include_router(router)
    if (settings.frontend_dist / "index.html").is_file():
        _serve_frontend(app, settings.frontend_dist)
    return app
