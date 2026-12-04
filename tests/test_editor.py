"""Part 2: Add, Remove, Bring back, Pin, Push and Cancel, and when a stream is unpublished."""

from pathlib import Path
from typing import Any

import pytest
from conftest import make_settings
from fake_keitaro import SEED_CAMPAIGN_ID, FakeKeitaro
from fastapi.testclient import TestClient
from sqlalchemy import select

from adrobot.db import make_engine, make_session_factory
from adrobot.models import Offer, StreamOffer

CAMPAIGN = SEED_CAMPAIGN_ID
GEO_STREAM = 1171
STREAM = 1172
NEW = 18010


@pytest.fixture
def fetched(client: TestClient, kt: FakeKeitaro) -> TestClient:
    """The seed campaign fetched: Flow 2 holds 18001/18002/18003 at 34/33/33."""
    assert client.post(f"/api/campaigns/{CAMPAIGN}/fetch").status_code == 200
    kt.requests.clear()
    return client


def post(client: TestClient, path: str, body: dict[str, Any] | None = None) -> Any:
    return client.post(f"/api/streams/{STREAM}{path}", json=body)


def ok(client: TestClient, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    response = post(client, path, body)
    assert response.status_code == 200, response.text
    return response.json()


def rows(state: dict[str, Any]) -> list[tuple[int, int, str]]:
    return [(o["id"], o["share"], o["status"]) for o in state["offers"]]


def pins(state: dict[str, Any]) -> dict[int, bool]:
    return {o["id"]: o["pinned"] for o in state["offers"]}


# --- Add -------------------------------------------------------------------------------------


def test_ac6_add_makes_25_x_4_and_the_stream_dirty(fetched: TestClient, kt: FakeKeitaro) -> None:
    state = ok(fetched, "/offers", {"offer_id": NEW})
    assert rows(state) == [
        (18001, 25, "active"),
        (18002, 25, "active"),
        (18003, 25, "active"),
        (NEW, 25, "active"),
    ]
    assert state["dirty"] is True
    assert state["offers"][-1]["name"] == kt.offers[NEW]["name"]
    assert kt.calls("PUT") == []


def test_rule16_add_of_an_active_offer_is_409(fetched: TestClient) -> None:
    response = post(fetched, "/offers", {"offer_id": 18001})
    assert response.status_code == 409
    assert "already active" in response.json()["detail"]


def test_rule16_add_of_a_removed_offer_brings_it_back(fetched: TestClient) -> None:
    ok(fetched, "/offers/18002/remove")
    state = ok(fetched, "/offers", {"offer_id": 18002})
    assert rows(state) == [(18002, 34, "active"), (18001, 33, "active"), (18003, 33, "active")]
    assert state["dirty"] is True  # 18002 is back with 34% instead of the published 33%


def test_rule16_add_of_an_unknown_offer_is_422(fetched: TestClient, kt: FakeKeitaro) -> None:
    response = post(fetched, "/offers", {"offer_id": 99999})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "offer_id"]
    assert [(c.method, c.path) for c in kt.requests] == [("GET", "/offers")]


def test_rule16_add_to_a_stream_without_offers_is_409(fetched: TestClient) -> None:
    response = fetched.post(f"/api/streams/{GEO_STREAM}/offers", json={"offer_id": NEW})
    assert response.status_code == 409


def test_rule24_unknown_stream_is_404(fetched: TestClient) -> None:
    assert fetched.post("/api/streams/4242/offers", json={"offer_id": NEW}).status_code == 404
    assert fetched.post("/api/streams/4242/offers/18001/remove").status_code == 404
    assert fetched.post("/api/streams/4242/cancel").status_code == 404


# --- Remove and Bring back -------------------------------------------------------------------


def test_ac6_remove_zeroes_the_share_and_rebalances_the_rest(fetched: TestClient) -> None:
    state = ok(fetched, "/offers/18002/remove")
    assert rows(state) == [(18001, 50, "active"), (18003, 50, "active"), (18002, 0, "removed")]
    assert state["dirty"] is True


def test_rule17_remove_drops_the_pin(fetched: TestClient) -> None:
    ok(fetched, "/offers/18002/pin", {"pinned": True})
    state = ok(fetched, "/offers/18002/remove")
    assert pins(state)[18002] is False


def test_rule17_remove_twice_is_409_and_unknown_offer_is_404(fetched: TestClient) -> None:
    ok(fetched, "/offers/18002/remove")
    assert post(fetched, "/offers/18002/remove").status_code == 409
    assert post(fetched, "/offers/18999/remove").status_code == 404


def test_ac6_bring_back_rebalances_with_the_remainder_to_it(fetched: TestClient) -> None:
    ok(fetched, "/offers/18001/remove")
    state = ok(fetched, "/offers/18001/restore")
    assert rows(state) == [(18001, 34, "active"), (18002, 33, "active"), (18003, 33, "active")]
    assert state["dirty"] is False  # back to exactly what is published


def test_rule18_bring_back_of_an_active_offer_is_409(fetched: TestClient) -> None:
    assert post(fetched, "/offers/18001/restore").status_code == 409


# --- Pin and share rebalancing ---------------------------------------------------------------


def test_ac6_pin_keeps_shares_and_does_not_make_the_stream_dirty(fetched: TestClient) -> None:
    state = ok(fetched, "/offers/18002/pin", {"pinned": True})
    assert rows(state) == [(18001, 34, "active"), (18002, 33, "active"), (18003, 33, "active")]
    assert pins(state) == {18001: False, 18002: True, 18003: False}
    assert state["dirty"] is False
    state = ok(fetched, "/offers/18002/pin", {"pinned": False})
    assert pins(state)[18002] is False


def test_rule19_pin_of_a_removed_offer_is_409(fetched: TestClient) -> None:
    ok(fetched, "/offers/18002/remove")
    assert post(fetched, "/offers/18002/pin", {"pinned": True}).status_code == 409


def test_rule20_video_flow_pinned_25_then_38_37_25(fetched: TestClient) -> None:
    ok(fetched, "/offers", {"offer_id": NEW})  # 25 x 4
    ok(fetched, "/offers/18001/pin", {"pinned": True})
    state = ok(fetched, "/offers/18002/remove")
    assert rows(state) == [
        (NEW, 38, "active"),
        (18003, 37, "active"),
        (18001, 25, "active"),
        (18002, 0, "removed"),
    ]


# --- Push ------------------------------------------------------------------------------------


def test_ac6_push_sends_only_active_offers_and_publishes(
    fetched: TestClient, kt: FakeKeitaro
) -> None:
    ok(fetched, "/offers", {"offer_id": NEW})
    ok(fetched, "/offers/18002/remove")

    state = ok(fetched, "/push")

    [put] = kt.calls("PUT")
    assert put.path == f"/streams/{STREAM}"
    assert put.json == {
        "offers": [
            {"offer_id": NEW, "share": 34, "state": "active"},
            {"offer_id": 18001, "share": 33, "state": "active"},
            {"offer_id": 18003, "share": 33, "state": "active"},
        ]
    }
    assert state["dirty"] is False
    assert rows(state)[-1] == (18002, 0, "removed")
    kt_offers = {link["offer_id"]: link["share"] for link in kt.streams[STREAM]["offers"]}
    assert kt_offers == {NEW: 34, 18001: 33, 18003: 33}


def test_rule22_push_sends_the_keitaro_link_state_back(client: TestClient, kt: FakeKeitaro) -> None:
    kt.update_stream(
        STREAM,
        {
            "offers": [
                {"offer_id": 18001, "share": 50, "state": "disabled"},
                {"offer_id": 18002, "share": 50, "state": "active"},
            ]
        },
    )
    client.post(f"/api/campaigns/{CAMPAIGN}/fetch")
    ok(client, "/offers", {"offer_id": NEW})
    ok(client, "/push")
    assert kt.calls("PUT")[0].json == {
        "offers": [
            {"offer_id": NEW, "share": 34, "state": "active"},
            {"offer_id": 18001, "share": 33, "state": "disabled"},
            {"offer_id": 18002, "share": 33, "state": "active"},
        ]
    }


def test_ac6_stream_made_by_the_stands_example_is_edited_and_pushed(
    client: TestClient, kt: FakeKeitaro
) -> None:
    # Both streams exactly as the test stand's curl examples create them by hand:
    # a "default" offers stream, no position and no action_type.
    campaign_id = kt.create_campaign({"name": "Made by hand"})["id"]
    kt.create_stream(
        {
            "campaign_id": campaign_id,
            "name": "Geo GM",
            "type": "regular",
            "schema": "redirect",
            "action_type": "http",
            "action_payload": "https://google.com",
            "filters": [{"name": "country", "mode": "accept", "payload": ["GM"]}],
        }
    )
    stream_id = kt.create_stream(
        {
            "campaign_id": campaign_id,
            "name": "Офферы",
            "type": "default",
            "schema": "landings",
            "offers": [{"offer_id": 18001, "share": 100, "state": "active"}],
        }
    )["id"]

    fetched = client.post(f"/api/campaigns/{campaign_id}/fetch").json()
    [offers_stream] = [s for s in fetched["streams"] if s["id"] == stream_id]
    assert offers_stream["type"] == "default"
    assert rows(offers_stream) == [(18001, 100, "active")]

    client.post(f"/api/streams/{stream_id}/offers", json={"offer_id": NEW})
    response = client.post(f"/api/streams/{stream_id}/push")

    assert response.status_code == 200, response.text
    assert kt.calls("PUT")[0].json == {
        "offers": [
            {"offer_id": 18001, "share": 50, "state": "active"},
            {"offer_id": NEW, "share": 50, "state": "active"},
        ]
    }


def test_ac6_push_without_changes_is_409_without_calling_keitaro(
    fetched: TestClient, kt: FakeKeitaro
) -> None:
    response = post(fetched, "/push")
    assert response.status_code == 409
    assert "no unpublished changes" in response.json()["detail"]
    assert kt.requests == []


def test_ac6_push_without_active_offers_is_409_without_calling_keitaro(
    fetched: TestClient, kt: FakeKeitaro
) -> None:
    for offer_id in (18001, 18002, 18003):
        ok(fetched, f"/offers/{offer_id}/remove")
    response = post(fetched, "/push")
    assert response.status_code == 409
    assert "no active offers" in response.json()["detail"]
    assert kt.requests == []


def test_ac6_push_with_shares_not_summing_to_100_is_409_without_calling_keitaro(
    client: TestClient, kt: FakeKeitaro
) -> None:
    kt.update_stream(
        STREAM,
        {
            "offers": [
                {"offer_id": 18001, "share": 60, "state": "active"},
                {"offer_id": 18002, "share": 60, "state": "active"},
            ]
        },
    )
    client.post(f"/api/campaigns/{CAMPAIGN}/fetch")
    ok(client, "/offers/18001/pin", {"pinned": True})
    ok(client, "/offers/18002/pin", {"pinned": True})
    state = ok(client, "/offers", {"offer_id": NEW})
    assert rows(state) == [(18001, 60, "active"), (18002, 60, "active"), (NEW, 0, "active")]
    kt.requests.clear()

    response = post(client, "/push")

    assert response.status_code == 409
    assert "sum to 120%" in response.json()["detail"]
    assert kt.requests == []


def test_ac6_push_with_shares_summing_below_100_is_409_without_calling_keitaro(
    client: TestClient, kt: FakeKeitaro
) -> None:
    kt.update_stream(
        STREAM,
        {
            "offers": [
                {"offer_id": 18001, "share": 50, "state": "active"},
                {"offer_id": 18002, "share": 40, "state": "active"},
                {"offer_id": 18003, "share": 10, "state": "active"},
            ]
        },
    )
    client.post(f"/api/campaigns/{CAMPAIGN}/fetch")
    ok(client, "/offers/18001/pin", {"pinned": True})
    ok(client, "/offers/18002/pin", {"pinned": True})
    state = ok(client, "/offers/18003/remove")
    assert rows(state) == [(18001, 50, "active"), (18002, 40, "active"), (18003, 0, "removed")]
    kt.requests.clear()

    response = post(client, "/push")

    assert response.status_code == 409
    assert "sum to 90%" in response.json()["detail"]
    assert kt.requests == []


def test_rule22_failed_push_is_502_and_keeps_the_stream_dirty(
    fetched: TestClient, kt: FakeKeitaro
) -> None:
    ok(fetched, "/offers/18002/remove")
    kt.fail_next("PUT", f"/streams/{STREAM}", status=500, error="put boom")
    response = post(fetched, "/push")
    assert response.status_code == 502
    assert "put boom" in response.json()["detail"]
    state = fetched.get(f"/api/campaigns/{CAMPAIGN}").json()["streams"][1]
    assert state["dirty"] is True


# --- Cancel ----------------------------------------------------------------------------------


def test_ac6_cancel_drops_unpublished_links_and_restores_the_rest(
    fetched: TestClient, tmp_path: Path
) -> None:
    ok(fetched, "/offers", {"offer_id": NEW})
    ok(fetched, "/offers/18002/remove")
    ok(fetched, "/offers/18003/pin", {"pinned": True})

    state = ok(fetched, "/cancel")

    assert rows(state) == [(18001, 34, "active"), (18002, 33, "active"), (18003, 33, "active")]
    assert state["dirty"] is False
    assert pins(state)[18003] is True  # pins are not rolled back
    engine = make_engine(make_settings(tmp_path).database_url)
    with make_session_factory(engine)() as session:
        assert session.get(Offer, NEW) is not None  # the catalog row stays
        links = session.scalars(select(StreamOffer.offer_id).where(StreamOffer.stream_id == STREAM))
        assert sorted(links) == [18001, 18002, 18003]
    engine.dispose()


def test_rule23_cancel_after_push_returns_to_the_pushed_state(fetched: TestClient) -> None:
    ok(fetched, "/offers/18002/remove")
    ok(fetched, "/push")
    ok(fetched, "/offers/18002/restore")
    state = ok(fetched, "/cancel")
    assert rows(state) == [(18001, 50, "active"), (18003, 50, "active"), (18002, 0, "removed")]
    assert state["dirty"] is False


def test_rule21_dirty_follows_status_and_share_changes(fetched: TestClient) -> None:
    assert ok(fetched, "/offers/18001/remove")["dirty"] is True
    assert ok(fetched, "/offers/18001/restore")["dirty"] is False  # 34/33/33 as published
    assert ok(fetched, "/offers/18003/remove")["dirty"] is True
    assert ok(fetched, "/offers/18003/restore")["dirty"] is True  # 18003 now has 34%
    assert ok(fetched, "/offers", {"offer_id": NEW})["dirty"] is True
    assert ok(fetched, f"/offers/{NEW}/remove")["dirty"] is True  # 18003 still has 34%


def test_rule21_a_never_published_removed_link_alone_keeps_the_stream_dirty(
    client: TestClient, kt: FakeKeitaro
) -> None:
    kt.update_stream(
        STREAM,
        {
            "offers": [
                {"offer_id": 18001, "share": 50, "state": "active"},
                {"offer_id": 18002, "share": 50, "state": "active"},
            ]
        },
    )
    client.post(f"/api/campaigns/{CAMPAIGN}/fetch")
    state = ok(client, "/offers", {"offer_id": NEW})
    assert rows(state) == [(NEW, 34, "active"), (18001, 33, "active"), (18002, 33, "active")]

    state = ok(client, f"/offers/{NEW}/remove")

    assert rows(state) == [(18001, 50, "active"), (18002, 50, "active"), (NEW, 0, "removed")]
    assert state["dirty"] is True  # the published offers are back to 50/50; NEW never was
    state = ok(client, "/cancel")
    assert rows(state) == [(18001, 50, "active"), (18002, 50, "active")]
    assert state["dirty"] is False
