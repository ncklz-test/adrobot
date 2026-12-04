"""Part 1: creating a campaign, its validation and its failures."""

import re
from typing import Any

import pytest
from conftest import AppFactory
from fake_keitaro import DOMAIN_ID, GROUP_ID, SOURCE_ID, FakeKeitaro
from fastapi.testclient import TestClient

OFFER = 18005
FORM = {"name": "  My campaign ", "geo": "au, mx AU", "offer_id": OFFER}


def create(client: TestClient, **changes: Any) -> Any:
    return client.post("/api/campaigns", json={**FORM, **changes})


def test_ac2_create_sends_the_campaign_and_two_streams(client: TestClient, kt: FakeKeitaro) -> None:
    response = create(client)

    assert response.status_code == 201, response.text
    assert [(c.method, c.path) for c in kt.requests] == [
        ("GET", "/offers"),
        ("GET", "/domains"),
        ("GET", "/groups"),
        ("GET", "/traffic_sources"),
        ("POST", "/campaigns"),
        ("POST", "/streams"),
        ("POST", "/streams"),
    ]
    assert kt.calls("GET", "/groups")[0].query == {"type": "campaigns"}
    assert kt.calls("POST", "/campaigns")[0].json == {
        "name": "My campaign",
        "type": "position",
        "state": "active",
        "domain_id": DOMAIN_ID,
        "group_id": GROUP_ID,
        "traffic_source_id": SOURCE_ID,
    }
    campaign_id = response.json()["id"]
    geo_stream, offers_stream = (call.json for call in kt.calls("POST", "/streams"))
    assert geo_stream == {
        "campaign_id": campaign_id,
        "name": "Geo AU, MX → Google",
        "type": "regular",
        "position": 1,
        "state": "active",
        "schema": "redirect",
        "action_type": "http",
        "action_payload": "https://google.com",
        "collect_clicks": True,
        "filter_or": False,
        "filters": [{"name": "country", "mode": "accept", "payload": ["AU", "MX"]}],
    }
    assert offers_stream == {
        "campaign_id": campaign_id,
        "name": "Offers",
        "type": "regular",
        "position": 2,
        "state": "active",
        "schema": "landings",
        "action_type": "http",
        "collect_clicks": True,
        "offers": [{"offer_id": OFFER, "share": 100, "state": "active"}],
    }


def test_rule10_create_returns_the_link_and_stores_both_streams_as_published(
    client: TestClient, kt: FakeKeitaro
) -> None:
    body = create(client).json()

    alias = body["alias"]
    assert re.fullmatch(r"[0-9a-f]{8}", alias)
    assert body["url"] == f"https://kt-fake.test/{alias}"
    assert body["name"] == "My campaign"
    geo_id, offers_id = (s["id"] for s in kt.campaign_streams(body["id"]))
    offer_name = kt.offers[OFFER]["name"]
    assert body["streams"] == [
        {
            "id": geo_id,
            "name": "Geo AU, MX → Google",
            "type": "regular",
            "position": 1,
            "has_offers": False,
            "dirty": False,
            "offers": [],
        },
        {
            "id": offers_id,
            "name": "Offers",
            "type": "regular",
            "position": 2,
            "has_offers": True,
            "dirty": False,
            "offers": [
                {
                    "id": OFFER,
                    "name": offer_name,
                    "share": 100,
                    "pinned": False,
                    "status": "active",
                    "state": "active",
                }
            ],
        },
    ]
    stored = client.get(f"/api/campaigns/{body['id']}").json()
    assert stored == {
        "id": body["id"],
        "name": "My campaign",
        "alias": alias,
        "keitaro_admin_url": f"http://kt-fake.test/admin/#!/campaign.editor/{body['id']}",
        "streams": body["streams"],
    }


def test_rule10_url_falls_back_to_the_domain_name(
    client: TestClient, kt: FakeKeitaro, monkeypatch: pytest.MonkeyPatch
) -> None:
    create_in_fake = kt.create_campaign

    def without_domain(payload: dict[str, Any], alias: str | None = None) -> dict[str, Any]:
        campaign = create_in_fake(payload, alias)
        del campaign["domain"]
        return campaign

    monkeypatch.setattr(kt, "create_campaign", without_domain)
    body = create(client).json()
    assert body["url"] == f"https://kt-fake.test/{body['alias']}"


def test_rule3_domain_is_matched_without_scheme_slash_and_case(
    make_client: AppFactory, kt: FakeKeitaro
) -> None:
    client = make_client(keitaro_domain="HTTPS://KT-Fake.test/")
    assert create(client).status_code == 201
    assert kt.calls("POST", "/campaigns")[0].json["domain_id"] == DOMAIN_ID


@pytest.mark.parametrize(
    ("setting", "value", "field", "expected"),
    [
        ("keitaro_domain", f" {DOMAIN_ID} ", "domain_id", DOMAIN_ID),
        ("keitaro_group", str(GROUP_ID), "group_id", GROUP_ID),
        ("keitaro_source", str(SOURCE_ID), "traffic_source_id", SOURCE_ID),
    ],
)
def test_rule3_setting_can_be_an_id(
    make_client: AppFactory,
    kt: FakeKeitaro,
    setting: str,
    value: str,
    field: str,
    expected: int,
) -> None:
    # The test stand names its domain only by ID (1813).
    client = make_client(**{setting: value})
    assert create(client).status_code == 201
    assert kt.calls("POST", "/campaigns")[0].json[field] == expected


def test_rule6c_create_uses_the_cached_catalog(client: TestClient, kt: FakeKeitaro) -> None:
    client.get("/api/offers")
    create(client)
    assert len(kt.calls("GET", "/offers")) == 1


@pytest.mark.parametrize(
    ("changes", "field", "message"),
    [
        ({"name": "   "}, "name", "Enter a campaign name"),
        ({"name": "x" * 201}, "name", "longer than 200"),
        ({"geo": "AU, XX"}, "geo", "Unknown country code: XX"),
        ({"geo": " , "}, "geo", "at least one"),
    ],
)
def test_ac3_invalid_name_or_geo_is_422_on_its_field(
    client: TestClient, kt: FakeKeitaro, changes: dict[str, Any], field: str, message: str
) -> None:
    response = create(client, **changes)
    assert response.status_code == 422
    [error] = response.json()["detail"]
    assert error["loc"] == ["body", field]
    assert message in error["msg"]
    assert kt.requests == []


def test_ac3_name_of_200_characters_is_accepted(client: TestClient) -> None:
    assert create(client, name="x" * 200).status_code == 201


def test_ac3_all_invalid_fields_are_reported_together(client: TestClient) -> None:
    response = create(client, name="", geo="ZZ")
    assert response.status_code == 422
    assert [e["loc"] for e in response.json()["detail"]] == [["body", "name"], ["body", "geo"]]


def test_ac3_unknown_offer_is_422_after_one_catalog_refresh(
    client: TestClient, kt: FakeKeitaro
) -> None:
    response = create(client, offer_id=99999)
    assert response.status_code == 422
    [error] = response.json()["detail"]
    assert error["loc"] == ["body", "offer_id"]
    assert "99999" in error["msg"]
    assert [(c.method, c.path) for c in kt.requests] == [("GET", "/offers")]


def test_ac3_inactive_offer_is_422(client: TestClient, kt: FakeKeitaro) -> None:
    kt.offers[OFFER]["state"] = "disabled"
    response = create(client)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "offer_id"]


@pytest.mark.parametrize(
    "form",
    [
        {"name": "n", "geo": "AU"},
        {"name": "n", "geo": "AU", "offer_id": "abc"},
        {"geo": "AU", "offer_id": 1},
    ],
)
def test_ac3_missing_or_mistyped_fields_are_422(
    client: TestClient, kt: FakeKeitaro, form: dict[str, Any]
) -> None:
    assert client.post("/api/campaigns", json=form).status_code == 422
    assert kt.requests == []


@pytest.mark.parametrize(
    ("setting", "variable"),
    [
        ("keitaro_domain", "KEITARO_DOMAIN"),
        ("keitaro_group", "KEITARO_GROUP"),
        ("keitaro_source", "KEITARO_SOURCE"),
    ],
)
def test_ac3_name_not_found_in_keitaro_is_502_with_the_variable_and_value(
    make_client: AppFactory, kt: FakeKeitaro, setting: str, variable: str
) -> None:
    client = make_client(**{setting: "NOPE-42"})
    response = create(client)
    assert response.status_code == 502
    assert variable in response.json()["detail"]
    assert "NOPE-42" in response.json()["detail"]
    assert kt.calls("POST", "/campaigns") == []


def test_rule3_empty_name_setting_is_502_without_calling_keitaro(
    make_client: AppFactory, kt: FakeKeitaro
) -> None:
    client = make_client(keitaro_domain="")
    response = create(client)
    assert response.status_code == 502
    assert "KEITARO_DOMAIN is empty" in response.json()["detail"]
    assert kt.requests == []


@pytest.mark.parametrize("streams_created", [0, 1])
def test_ac3_stream_failure_deletes_the_campaign(
    client: TestClient, kt: FakeKeitaro, streams_created: int
) -> None:
    campaign_id = max(kt.campaigns) + 1  # the campaign this request creates
    kt.fail_next("POST", "/streams", status=500, error="stream boom", after=streams_created)

    response = create(client)

    assert response.status_code == 502
    assert len(kt.calls("POST", "/streams")) == streams_created + 1
    [deleted] = kt.calls("DELETE")
    assert deleted.path == f"/campaigns/{campaign_id}"
    assert campaign_id not in kt.campaigns
    assert kt.campaign_streams(campaign_id) == []
    detail = response.json()["detail"]
    assert "stream boom" in detail
    assert f"Campaign {campaign_id} was deleted in Keitaro" in detail
    assert client.get(f"/api/campaigns/{campaign_id}").status_code == 404


def test_rule9_failed_delete_names_the_campaign_left_behind(
    client: TestClient, kt: FakeKeitaro
) -> None:
    next_id = max(kt.campaigns) + 1
    kt.fail_next("POST", "/streams", status=406, error="schema: bad")
    kt.fail_next("DELETE", f"/campaigns/{next_id}", status=500, error="delete boom")

    response = create(client)

    assert response.status_code == 502
    detail = response.json()["detail"]
    assert "schema: bad" in detail
    assert "delete boom" in detail
    assert f"campaign {next_id} is left in Keitaro" in detail
    assert next_id in kt.campaigns


def test_rule11_keitaro_error_on_campaign_create_is_502_with_its_text(
    client: TestClient, kt: FakeKeitaro
) -> None:
    kt.fail_next("POST", "/campaigns", status=406, error="name: Name has already used")
    response = create(client)
    assert response.status_code == 502
    assert response.json() == {"detail": "Keitaro error (HTTP 406): name: Name has already used"}
    assert kt.calls("POST", "/streams") == []
