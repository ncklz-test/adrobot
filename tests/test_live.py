"""Live smoke test: the app against the Keitaro in `.env` (the employer's test stand).

Skipped unless pytest runs with ``--live``: ``uv run pytest tests/test_live.py --live``. It goes
through the app's own API the way the browser does: create a campaign with its two streams,
Fetch it, add an offer, Push, read the streams back from Keitaro and delete the campaign.
The stand logs every call; one run adds 12 entries to its journal.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from conftest import BASE_URL, JSON_HEADERS, create_schema
from fastapi.testclient import TestClient

from adrobot.api import create_app
from adrobot.config import Settings
from adrobot.creator import GEO_REDIRECT_URL

ROOT = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.live


def test_live_create_fetch_add_push_and_delete(
    request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    # Checked here too: with --noconftest the skip hook in conftest.py never runs.
    if not request.config.getoption("--live", default=False):
        pytest.skip("calls the real Keitaro from .env; run with --live")
    settings = Settings(
        _env_file=ROOT / ".env",  # type: ignore[call-arg]
        database_url=f"sqlite:///{(tmp_path / 'live.db').as_posix()}",
        frontend_dist=tmp_path / "no-dist",
    )
    if not settings.keitaro_configured:
        pytest.skip("KEITARO_URL and KEITARO_API_KEY are not set")
    create_schema(settings)
    app = create_app(settings)
    name = f"adrobot live smoke {datetime.now(UTC):%Y-%m-%d %H:%M:%S}"

    with TestClient(app, base_url=BASE_URL, headers=JSON_HEADERS) as client:
        offers = client.get("/api/offers")  # GET /offers
        assert offers.status_code == 200, offers.text
        first, second = (offer["id"] for offer in offers.json()[:2])

        # GET /domains, /groups, /traffic_sources; POST /campaigns; POST /streams twice
        created = client.post("/api/campaigns", json={"name": name, "geo": "AU", "offer_id": first})
        assert created.status_code == 201, created.text
        campaign_id = created.json()["id"]
        try:
            fetched = client.post(f"/api/campaigns/{campaign_id}/fetch")  # GET campaign, streams
            assert fetched.status_code == 200, fetched.text
            state = fetched.json()
            assert state["keitaro_admin_url"] == (
                f"{settings.keitaro_admin_url}/#!/campaign.editor/{campaign_id}"
            )
            geo, offers_stream = state["streams"]
            assert (geo["position"], geo["has_offers"]) == (1, False)
            assert [(o["id"], o["share"], o["status"]) for o in offers_stream["offers"]] == [
                (first, 100, "active")
            ]

            stream_id = offers_stream["id"]
            added = client.post(f"/api/streams/{stream_id}/offers", json={"offer_id": second})
            assert added.status_code == 200, added.text
            assert sorted(o["share"] for o in added.json()["offers"]) == [50, 50]
            pushed = client.post(f"/api/streams/{stream_id}/push")  # PUT /streams/{id}
            assert pushed.status_code == 200, pushed.text
            assert pushed.json()["dirty"] is False

            # What the tracker stored: GET /campaigns/{id}/streams
            geo_kt, offers_kt = app.state.keitaro.list_streams(campaign_id)
            assert (geo_kt["schema"], geo_kt["action_payload"]) == ("redirect", GEO_REDIRECT_URL)
            assert [(f["name"], f["mode"], f["payload"]) for f in geo_kt["filters"]] == [
                ("country", "accept", ["AU"])
            ]
            assert {(o["offer_id"], o["share"], o["state"]) for o in offers_kt["offers"]} == {
                (first, 50, "active"),
                (second, 50, "active"),
            }
        finally:
            app.state.keitaro.delete_campaign(campaign_id)  # DELETE /campaigns/{id}
