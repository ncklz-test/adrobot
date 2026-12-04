"""The campaign list and Fetch streams from KT."""

from typing import Any

from fake_keitaro import SEED_CAMPAIGN_ID, FakeKeitaro
from fastapi.testclient import TestClient

CAMPAIGN = SEED_CAMPAIGN_ID
GEO_STREAM = 1171
OFFERS_STREAM = 1172


def fetch(client: TestClient, campaign_id: int = CAMPAIGN) -> Any:
    response = client.post(f"/api/campaigns/{campaign_id}/fetch")
    assert response.status_code == 200, response.text
    return response.json()


def stream(state: dict[str, Any], stream_id: int) -> dict[str, Any]:
    return next(s for s in state["streams"] if s["id"] == stream_id)


def offers(state: dict[str, Any], stream_id: int = OFFERS_STREAM) -> list[tuple[int, int, str]]:
    return [(o["id"], o["share"], o["status"]) for o in stream(state, stream_id)["offers"]]


def set_kt_offers(kt: FakeKeitaro, *links: tuple[int, int] | tuple[int, int, str]) -> None:
    kt.update_stream(
        OFFERS_STREAM,
        {
            "offers": [
                {
                    "offer_id": link[0],
                    "share": link[1],
                    "state": link[2] if len(link) > 2 else "active",
                }
                for link in links
            ]
        },
    )


def test_rule12_campaign_list_comes_from_keitaro(client: TestClient, kt: FakeKeitaro) -> None:
    response = client.get("/api/campaigns")
    assert response.json() == [{"id": CAMPAIGN, "name": "campaign 2", "alias": "5f3a9c21"}]
    assert [(c.method, c.path) for c in kt.requests] == [("GET", "/campaigns")]


def test_rule13_campaign_not_fetched_yet_is_404(client: TestClient, kt: FakeKeitaro) -> None:
    response = client.get(f"/api/campaigns/{CAMPAIGN}")
    assert response.status_code == 404
    assert "fetch it from Keitaro" in response.json()["detail"]
    assert kt.requests == []


def test_ac4_fetch_lays_out_streams_as_in_keitaro(client: TestClient, kt: FakeKeitaro) -> None:
    state = fetch(client)

    names = {offer_id: kt.offers[offer_id]["name"] for offer_id in (18001, 18002, 18003)}
    assert state == {
        "id": CAMPAIGN,
        "name": "campaign 2",
        "alias": "5f3a9c21",
        "keitaro_admin_url": f"http://kt-fake.test/admin/#!/campaign.editor/{CAMPAIGN}",
        "streams": [
            {
                "id": GEO_STREAM,
                "name": "Flow 1",
                "type": "regular",
                "position": 1,
                "has_offers": False,
                "dirty": False,
                "offers": [],
            },
            {
                "id": OFFERS_STREAM,
                "name": "Flow 2",
                "type": "regular",
                "position": 2,
                "has_offers": True,
                "dirty": False,
                "offers": [
                    {
                        "id": i,
                        "name": names[i],
                        "share": s,
                        "pinned": False,
                        "status": "active",
                        "state": "active",
                    }
                    for i, s in ((18001, 34), (18002, 33), (18003, 33))
                ],
            },
        ],
    }
    assert [(c.method, c.path) for c in kt.requests] == [
        ("GET", f"/campaigns/{CAMPAIGN}"),
        ("GET", f"/campaigns/{CAMPAIGN}/streams"),
        ("GET", "/offers"),
    ]
    assert client.get(f"/api/campaigns/{CAMPAIGN}").json() == state


def test_rule6c_second_fetch_uses_cached_offer_names(client: TestClient, kt: FakeKeitaro) -> None:
    fetch(client)
    fetch(client)
    assert len(kt.calls("GET", "/offers")) == 1


def test_ac4_landings_stream_without_offers_is_shown_as_a_header(
    client: TestClient, kt: FakeKeitaro
) -> None:
    created = kt.create_stream(
        {
            "campaign_id": CAMPAIGN,
            "name": "Flow 3",
            "type": "regular",
            "position": 3,
            "schema": "landings",
            "action_type": "http",
        }
    )
    state = fetch(client)
    assert stream(state, created["id"]) == {
        "id": created["id"],
        "name": "Flow 3",
        "type": "regular",
        "position": 3,
        "has_offers": False,
        "dirty": False,
        "offers": [],
    }


def test_rule14_offer_new_in_keitaro_is_added_active_with_its_share(
    client: TestClient, kt: FakeKeitaro
) -> None:
    fetch(client)
    set_kt_offers(kt, (18001, 30), (18002, 30), (18003, 30), (18010, 10))
    state = fetch(client)
    assert offers(state) == [
        (18001, 30, "active"),
        (18002, 30, "active"),
        (18003, 30, "active"),
        (18010, 10, "active"),
    ]
    assert stream(state, OFFERS_STREAM)["dirty"] is False


def test_ac4_offer_gone_from_keitaro_becomes_removed(client: TestClient, kt: FakeKeitaro) -> None:
    fetch(client)
    set_kt_offers(kt, (18001, 50), (18003, 50))
    state = fetch(client)
    assert offers(state) == [(18001, 50, "active"), (18003, 50, "active"), (18002, 0, "removed")]
    assert stream(state, OFFERS_STREAM)["dirty"] is False


def test_rule14_shares_are_not_recalculated(client: TestClient, kt: FakeKeitaro) -> None:
    set_kt_offers(kt, (18001, 50), (18002, 40))
    state = fetch(client)
    assert offers(state) == [(18001, 50, "active"), (18002, 40, "active")]


def test_rule15_tied_shares_are_ordered_by_offer_id(client: TestClient, kt: FakeKeitaro) -> None:
    set_kt_offers(kt, (18003, 50), (18001, 50))
    state = fetch(client)
    assert offers(state) == [(18001, 50, "active"), (18003, 50, "active")]
    assert offers(client.get(f"/api/campaigns/{CAMPAIGN}").json()) == offers(state)


def test_rule15_removed_offers_come_after_active_ones_at_0_percent(
    client: TestClient, kt: FakeKeitaro
) -> None:
    fetch(client)
    set_kt_offers(kt, (18002, 50), (18003, 50), (18010, 0))
    state = fetch(client)
    assert offers(state) == [
        (18002, 50, "active"),
        (18003, 50, "active"),
        (18010, 0, "active"),
        (18001, 0, "removed"),
    ]


def test_rule14_pins_are_kept(client: TestClient, kt: FakeKeitaro) -> None:
    fetch(client)
    client.post(f"/api/streams/{OFFERS_STREAM}/offers/18002/pin", json={"pinned": True})
    set_kt_offers(kt, (18001, 20), (18002, 40), (18003, 40))
    state = fetch(client)
    pinned = {o["id"]: o["pinned"] for o in stream(state, OFFERS_STREAM)["offers"]}
    assert pinned == {18001: False, 18002: True, 18003: False}


def test_rule14_disabled_link_state_is_kept_and_marked(client: TestClient, kt: FakeKeitaro) -> None:
    set_kt_offers(kt, (18001, 50, "disabled"), (18002, 50))
    state = fetch(client)
    [first, second] = stream(state, OFFERS_STREAM)["offers"]
    assert first["name"] == kt.offers[18001]["name"]
    assert (first["status"], first["state"]) == ("active", "disabled")
    assert (second["status"], second["state"]) == ("active", "active")


def test_rule14_unpublished_edits_are_dropped(client: TestClient, kt: FakeKeitaro) -> None:
    fetch(client)
    client.post(f"/api/streams/{OFFERS_STREAM}/offers", json={"offer_id": 18010})
    client.post(f"/api/streams/{OFFERS_STREAM}/offers/18002/remove")
    state = fetch(client)
    assert offers(state) == [(18001, 34, "active"), (18002, 33, "active"), (18003, 33, "active")]
    assert stream(state, OFFERS_STREAM)["dirty"] is False


def test_rule14_stream_gone_from_keitaro_is_deleted(client: TestClient, kt: FakeKeitaro) -> None:
    fetch(client)
    del kt.streams[GEO_STREAM]
    state = fetch(client)
    assert [s["id"] for s in state["streams"]] == [OFFERS_STREAM]


def test_rule14_stream_fields_follow_keitaro(client: TestClient, kt: FakeKeitaro) -> None:
    fetch(client)
    kt.update_stream(GEO_STREAM, {"name": "Geo AU", "position": 5})
    kt.campaigns[CAMPAIGN]["name"] = "campaign 2 renamed"
    state = fetch(client)
    assert state["name"] == "campaign 2 renamed"
    assert [(s["id"], s["name"], s["position"]) for s in state["streams"]] == [
        (OFFERS_STREAM, "Flow 2", 2),
        (GEO_STREAM, "Geo AU", 5),
    ]


def test_rule14_offer_missing_from_the_catalog_is_named_by_id(
    client: TestClient, kt: FakeKeitaro
) -> None:
    kt.streams[OFFERS_STREAM]["offers"].append(
        {"id": 9, "stream_id": OFFERS_STREAM, "offer_id": 55555, "state": "active", "share": 0}
    )
    state = fetch(client)
    assert stream(state, OFFERS_STREAM)["offers"][-1]["name"] == "Offer #55555"


def test_rule6d_fetch_ignores_unknown_and_missing_fields(
    client: TestClient, kt: FakeKeitaro
) -> None:
    kt.streams[OFFERS_STREAM]["offers"].append({"offer_id": "junk"})
    kt.streams[OFFERS_STREAM]["unexpected"] = {"x": 1}
    del kt.streams[GEO_STREAM]["type"]
    state = fetch(client)
    assert stream(state, GEO_STREAM)["type"] == ""
    assert len(offers(state)) == 3


def test_rule11_fetch_of_a_campaign_missing_in_keitaro_is_502(
    client: TestClient, kt: FakeKeitaro
) -> None:
    response = client.post("/api/campaigns/999/fetch")
    assert response.status_code == 502
    assert response.json() == {"detail": "Keitaro error (HTTP 404): Campaign not found"}
