"""In-memory fake of the Keitaro Admin API v1, shaped after the assignment's emulator.

Implements only the endpoints adrobot uses (listed in ``adrobot.keitaro``). Every request is
recorded so tests can assert payloads and call counts, and ``fail_next`` makes the next matching
call fail.

Run it on its own for local demos::

    uv run python tests/fake_keitaro.py [--port 8100]

then point the backend at it with ``KEITARO_URL=http://127.0.0.1:8100`` and
``KEITARO_API_KEY=fake-key``.
"""

import argparse
import json
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import count
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, FastAPI, Request
from fastapi.responses import JSONResponse

API_KEY = "fake-key"  # a fixed key for a fake tracker; never a real one
PREFIX = "/admin_api/v1"

DOMAIN_ID = 1813
GROUP_ID = 10332
SOURCE_ID = 836
SEED_CAMPAIGN_ID = 646

_OFFER_SEED = [
    ("Detoxin", "HAIR", "CL"),
    ("Cardiol", "HYPER", "MX"),
    ("Prostamid", "PROST", "PE"),
    ("Flexumgel", "JOINT", "CO"),
    ("Diabextan", "DIAB", "EC"),
    ("Keto Light", "SLIM", "ES"),
    ("Hondrocream", "JOINT", "IT"),
    ("Normalife", "HYPER", "DE"),
    ("Visiorax", "EYES", "PL"),
    ("Fungent", "FUNG", "RO"),
    ("Dermatix", "SKIN", "AU"),
    ("Uromexil", "PROST", "FR"),
    ("Oculax", "EYES", "CZ"),
    ("Hemoxin", "HEMO", "BG"),
    ("Slimfit", "SLIM", "PT"),
    ("Artrolux", "JOINT", "GR"),
    ("Glucoactive", "DIAB", "HU"),
    ("Varicobooster", "VARIC", "SK"),
    ("Parazitol", "PARA", "LT"),
    ("Hairex", "HAIR", "LV"),
    ("Bioveliss", "SLIM", "AR"),
    ("Hypertea", "HYPER", "BR"),
    ("Optivisum", "EYES", "CL"),
    ("Nicozero", "SMOKE", "MX"),
    ("Alcobarrier", "ALCO", "PE"),
    ("Insulinorm", "DIAB", "CO"),
    ("Ostelife", "JOINT", "EC"),
    ("Cardioton", "HYPER", "AU"),
    ("Bustural", "BEAUTY", "GB"),
    ("Collagent", "BEAUTY", "CA"),
]
FIRST_OFFER_ID = 18001


@dataclass(frozen=True)
class Call:
    """One recorded request. ``path`` is relative to ``/admin_api/v1``."""

    method: str
    path: str
    query: dict[str, str]
    json: Any


@dataclass
class _Fault:
    method: str
    path: str
    status: int
    error: str
    after: int  # matching requests still to let through before failing


class FakeError(Exception):
    def __init__(self, status: int, error: str) -> None:
        super().__init__(error)
        self.status = status
        self.error = error


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")


def _offer(offer_id: int, brand: str, vertical: str, geo: str) -> dict[str, Any]:
    code = brand.replace(" ", "")[:3].upper()
    return {
        "id": offer_id,
        "name": f"{offer_id} {brand} [{vertical}-{geo}-{code}] [pl es -]",
        "group_id": 7101,
        "action_type": "local_file",
        "action_payload": "",
        "affiliate_network_id": 53,
        "payout_value": 30.0,
        "payout_currency": "USD",
        "payout_type": "CPA",
        "state": "active",
        "created_at": "2026-11-01 00:00:00",
        "updated_at": "2026-11-01 00:00:00",
        "payout_auto": True,
        "payout_upsell": True,
        "country": [geo],
        "notes": "",
        "action_options": {},
        "values": "",
    }


class FakeKeitaro:
    """The state of one fake tracker: catalogs, campaigns, streams and the request log."""

    def __init__(self, api_key: str = API_KEY) -> None:
        self.api_key = api_key
        self.requests: list[Call] = []
        self._faults: list[_Fault] = []
        self._campaign_ids = count(SEED_CAMPAIGN_ID)
        self._stream_ids = count(1171)
        self._link_ids = count(1865)
        self._filter_ids = count(620)

        self.domains: list[dict[str, Any]] = [
            {
                "id": DOMAIN_ID,
                "name": "kt-fake.test",
                "is_ssl": True,
                "network_status": "active",
                "default_campaign_id": None,
                "state": "active",
                "catch_not_found": False,
                "notes": "",
                "ssl_redirect": True,
                "allow_indexing": False,
                "group_id": None,
                "status": "active",
            }
        ]
        self.groups: list[dict[str, Any]] = [
            {"id": GROUP_ID, "name": "FORTESTS", "position": 0, "type": "campaigns"}
        ]
        self.traffic_sources: list[dict[str, Any]] = [
            {
                "id": SOURCE_ID,
                "name": "FORTESTS",
                "postback_url": "",
                "postback_statuses": [],
                "template_name": "",
                "accept_parameters": False,
                "parameters": {},
                "state": "active",
                "notes": "",
                "traffic_loss": 0,
            }
        ]
        self.offers: dict[int, dict[str, Any]] = {
            FIRST_OFFER_ID + n: _offer(FIRST_OFFER_ID + n, *seed)
            for n, seed in enumerate(_OFFER_SEED)
        }
        self.campaigns: dict[int, dict[str, Any]] = {}
        self.streams: dict[int, dict[str, Any]] = {}
        self._seed_campaign()

    # --- test helpers -------------------------------------------------------------------------

    def fail_next(
        self,
        method: str,
        path: str,
        status: int = 500,
        error: str = "Internal Server Error",
        after: int = 0,
    ) -> None:
        """Make a ``method path`` request (path relative to the API root) fail once with
        ``{"error": error}``: the next one, or the one after ``after`` successful ones."""
        self._faults.append(_Fault(method.upper(), path, status, error, after))

    def calls(self, method: str | None = None, path: str | None = None) -> list[Call]:
        return [
            call
            for call in self.requests
            if (method is None or call.method == method.upper())
            and (path is None or call.path == path)
        ]

    def campaign_streams(self, campaign_id: int) -> list[dict[str, Any]]:
        streams = [s for s in self.streams.values() if s["campaign_id"] == campaign_id]
        return sorted(streams, key=lambda s: (s["position"], s["id"]))

    def take_fault(self, method: str, path: str) -> _Fault | None:
        for fault in self._faults:
            if fault.method == method and fault.path == path:
                if fault.after:
                    fault.after -= 1
                    return None
                self._faults.remove(fault)
                return fault
        return None

    # --- domain logic -------------------------------------------------------------------------

    def _seed_campaign(self) -> None:
        campaign = self.create_campaign(
            {
                "name": "campaign 2",
                "type": "position",
                "state": "active",
                "domain_id": DOMAIN_ID,
                "group_id": GROUP_ID,
                "traffic_source_id": SOURCE_ID,
            },
            alias="5f3a9c21",
        )
        self.create_stream(
            {
                "campaign_id": campaign["id"],
                "name": "Flow 1",
                "type": "regular",
                "position": 1,
                "schema": "redirect",
                "action_type": "http",
                "action_payload": "https://google.com",
                "filters": [{"name": "country", "mode": "accept", "payload": ["AU"]}],
            }
        )
        self.create_stream(
            {
                "campaign_id": campaign["id"],
                "name": "Flow 2",
                "type": "regular",
                "position": 2,
                "schema": "landings",
                "action_type": "http",
                "offers": [
                    {"offer_id": FIRST_OFFER_ID, "share": 34, "state": "active"},
                    {"offer_id": FIRST_OFFER_ID + 1, "share": 33, "state": "active"},
                    {"offer_id": FIRST_OFFER_ID + 2, "share": 33, "state": "active"},
                ],
            }
        )

    def find_campaign(self, campaign_id: int) -> dict[str, Any]:
        campaign = self.campaigns.get(campaign_id)
        if campaign is None:
            raise FakeError(404, "Campaign not found")
        return campaign

    def create_campaign(self, payload: dict[str, Any], alias: str | None = None) -> dict[str, Any]:
        name = payload.get("name")
        if not isinstance(name, str) or not name.strip():
            raise FakeError(406, "name: field required")
        kind = _enum(payload, "type", ("position", "weight"), "position")
        state = _enum(payload, "state", ("active", "disabled"), "active")
        domain = self._find(self.domains, payload.get("domain_id"), "domain_id", "domain")
        group = self._find(self.groups, payload.get("group_id"), "group_id", "group")
        source = self._find(
            self.traffic_sources, payload.get("traffic_source_id"), "traffic_source_id", "source"
        )
        campaign_id = next(self._campaign_ids)
        now = _now()
        domain_url = None
        if domain is not None:
            scheme = "https" if domain["is_ssl"] else "http"
            domain_url = f"{scheme}://{domain['name']}/"
        campaign = {
            "id": campaign_id,
            "alias": payload.get("alias") or alias or secrets.token_hex(4),
            "name": name,
            "type": kind,
            "uniqueness_method": "ip",
            "cookies_ttl": 24,
            "position": 9999,
            "cost_type": "CPC",
            "cost_value": 0,
            "cost_currency": "USD",
            "bind_visitors": "",
            "cost_auto": False,
            "notes": "",
            "parameters": {},
            "uniqueness_use_cookies": True,
            "traffic_loss": 0,
            "bypass_cache": False,
            "uniqueness_param": "",
            "state": state,
            "group_id": group["id"] if group else None,
            "traffic_source_id": source["id"] if source else None,
            "domain_id": domain["id"] if domain else None,
            "created_at": now,
            "updated_at": now,
            "domain": domain_url,
            "postbacks": [],
            "group": group["name"] if group else None,
        }
        self.campaigns[campaign_id] = campaign
        return campaign

    def create_stream(self, payload: dict[str, Any]) -> dict[str, Any]:
        for field in ("campaign_id", "name"):  # the stand requires only these two
            if payload.get(field) in (None, ""):
                raise FakeError(406, f"{field}: field required")
        campaign_id = payload["campaign_id"]
        if campaign_id not in self.campaigns:
            raise FakeError(406, f"campaign_id: campaign {campaign_id} does not exist")
        stream_id = next(self._stream_ids)
        stream = {
            "id": stream_id,
            "name": payload["name"],
            "campaign_id": campaign_id,
            "position": payload.get("position", len(self.campaign_streams(campaign_id)) + 1),
            "state": "active",
            "created_at": _now(),
            "type": "regular",
            "action_options": None,
            "comments": None,
            "action_type": "http",
            "action_payload": None,
            "schema": "landings",
            "collect_clicks": True,
            "filter_or": False,
            "weight": 0,
            "offer_selection": "before_click",
            "filters": [],
            "triggers": [],
            "landings": [],
            "offers": [],
        }
        self._apply(stream, payload)
        self.streams[stream_id] = stream
        return stream

    def update_stream(self, stream_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        stream = self.streams.get(stream_id)
        if stream is None:
            raise FakeError(404, "Stream not found")
        self._apply(stream, payload)
        return stream

    def _apply(self, stream: dict[str, Any], payload: dict[str, Any]) -> None:
        """Validate a partial stream payload, then copy it onto ``stream``."""
        changes: dict[str, Any] = {}
        if "type" in payload:
            changes["type"] = _enum(payload, "type", ("forced", "regular", "default"), "regular")
        if "schema" in payload:
            changes["schema"] = _enum(payload, "schema", ("landings", "redirect", "action"), "")
        if "state" in payload:
            changes["state"] = _enum(payload, "state", ("active", "disabled"), "active")
        for field in ("name", "position", "action_type", "action_payload", "weight", "comments"):
            if field in payload:
                changes[field] = payload[field]
        for field in ("collect_clicks", "filter_or"):
            if field in payload:
                changes[field] = bool(payload[field])
        if "filters" in payload:
            changes["filters"] = self._filters(stream["id"], payload["filters"])
        if "offers" in payload:
            changes["offers"] = self._links(stream, payload["offers"])
        stream.update(changes)
        stream["updated_at"] = _now()

    def _filters(self, stream_id: int, items: Any) -> list[dict[str, Any]]:
        if not isinstance(items, list):
            raise FakeError(406, "filters: must be a list")
        filters = []
        for item in items:
            if not isinstance(item, dict) or not item.get("name"):
                raise FakeError(406, "filter.name: field required")
            mode = _enum(item, "mode", ("accept", "reject"), "")
            if not mode:
                raise FakeError(406, "filter.mode: field required")
            filter_id = next(self._filter_ids)
            filters.append(
                {
                    "id": filter_id,
                    "stream_id": stream_id,
                    "name": item["name"],
                    "mode": mode,
                    "payload": item.get("payload"),
                    "oid": filter_id,
                }
            )
        return filters

    def _links(self, stream: dict[str, Any], items: Any) -> list[dict[str, Any]]:
        """Build a new offer list; links of offers that stay keep their id."""
        if not isinstance(items, list):
            raise FakeError(406, "offers: must be a list")
        old = {link["offer_id"]: link for link in stream.get("offers", [])}
        links = []
        now = _now()
        for item in items:
            if not isinstance(item, dict) or "offer_id" not in item:
                raise FakeError(406, "offer.offer_id: field required")
            offer_id = item["offer_id"]
            if offer_id not in self.offers:
                raise FakeError(406, f"offers: offer {offer_id} does not exist")
            share = item.get("share")
            if not isinstance(share, int) or isinstance(share, bool):
                raise FakeError(406, "offer.share: field required")
            state = item.get("state", "active")
            if state not in ("active", "disabled"):
                raise FakeError(406, f"offer.state: '{state}' is not one of ['active', 'disabled']")
            kept = old.get(offer_id)
            links.append(
                {
                    "id": kept["id"] if kept else next(self._link_ids),
                    "stream_id": stream["id"],
                    "offer_id": offer_id,
                    "state": state,
                    "share": share,
                    "created_at": kept["created_at"] if kept else now,
                    "updated_at": now,
                }
            )
        return links

    @staticmethod
    def _find(
        items: list[dict[str, Any]], wanted: Any, field: str, noun: str
    ) -> dict[str, Any] | None:
        if wanted is None:
            return None
        for item in items:
            if str(item["id"]) == str(wanted):
                return item
        raise FakeError(406, f"{field}: {noun} {wanted} does not exist")


def _enum(payload: dict[str, Any], field: str, allowed: tuple[str, ...], default: str) -> str:
    value = payload.get(field, default)
    if value != default and value not in allowed:
        raise FakeError(406, f"{field}: '{value}' is not one of {list(allowed)}")
    return value


def create_fake_keitaro(kt: FakeKeitaro | None = None) -> FastAPI:
    """A FastAPI app serving ``kt`` (a fresh tracker when omitted) under ``/admin_api/v1``."""
    kt = kt or FakeKeitaro()

    async def record_and_check(request: Request) -> None:
        raw = await request.body()
        try:
            payload = json.loads(raw) if raw else None
        except ValueError:
            payload = raw.decode(errors="replace")
        method = request.method
        path = request.url.path.removeprefix(PREFIX)
        kt.requests.append(Call(method, path, dict(request.query_params), payload))
        if request.headers.get("Api-Key") != kt.api_key:
            raise FakeError(401, "Unauthorized")
        fault = kt.take_fault(method, path)
        if fault is not None:
            raise FakeError(fault.status, fault.error)

    router = APIRouter(prefix=PREFIX, dependencies=[Depends(record_and_check)])

    @router.get("/campaigns")
    async def list_campaigns() -> list[dict[str, Any]]:
        return list(kt.campaigns.values())

    @router.post("/campaigns")
    async def create_campaign(payload: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
        return kt.create_campaign(payload)

    @router.get("/campaigns/{campaign_id}")
    async def get_campaign(campaign_id: int) -> dict[str, Any]:
        return kt.find_campaign(campaign_id)

    @router.delete("/campaigns/{campaign_id}")
    async def delete_campaign(campaign_id: int) -> dict[str, Any]:
        # The stand deletes the campaign together with its streams; there is no archive.
        campaign = kt.find_campaign(campaign_id)
        del kt.campaigns[campaign_id]
        for stream in kt.campaign_streams(campaign_id):
            del kt.streams[stream["id"]]
        return campaign

    @router.get("/campaigns/{campaign_id}/streams")
    async def list_streams(campaign_id: int) -> list[dict[str, Any]]:
        kt.find_campaign(campaign_id)
        return kt.campaign_streams(campaign_id)

    @router.post("/streams")
    async def create_stream(payload: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
        return kt.create_stream(payload)

    @router.put("/streams/{stream_id}")
    async def update_stream(
        stream_id: int, payload: Annotated[dict[str, Any], Body()]
    ) -> dict[str, Any]:
        return kt.update_stream(stream_id, payload)

    @router.get("/offers")
    async def list_offers() -> list[dict[str, Any]]:
        return list(kt.offers.values())

    @router.get("/domains")
    async def list_domains() -> list[dict[str, Any]]:
        return kt.domains

    @router.get("/groups")
    async def list_groups(type: str = "campaigns") -> list[dict[str, Any]]:
        return [group for group in kt.groups if group["type"] == type]

    @router.get("/traffic_sources")
    async def list_traffic_sources() -> list[dict[str, Any]]:
        return kt.traffic_sources

    app = FastAPI(title="Fake Keitaro", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.kt = kt
    app.include_router(router)

    @app.exception_handler(FakeError)
    async def fake_error(_request: Request, exc: FakeError) -> JSONResponse:
        return JSONResponse({"error": exc.error}, status_code=exc.status)

    return app


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description="Run the fake Keitaro Admin API.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8100)
    args = parser.parse_args()
    url = f"http://{args.host}:{args.port}{PREFIX}"
    print(f"Fake Keitaro on {url}  Api-Key: {API_KEY}", flush=True)
    uvicorn.run(create_fake_keitaro(), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
