"""The fake Keitaro answers like the assignment's emulator: 401 on a wrong key, 406 on invalid
data, PUT replacing a stream's offers, DELETE removing a campaign with its streams; its seed and
request log."""

import re
from collections.abc import Iterator
from typing import Any

import pytest
from fake_keitaro import API_KEY, PREFIX, SEED_CAMPAIGN_ID, FakeKeitaro, create_fake_keitaro
from fastapi.testclient import TestClient


@pytest.fixture
def api(kt: FakeKeitaro) -> Iterator[TestClient]:
    with TestClient(create_fake_keitaro(kt), headers={"Api-Key": API_KEY}) as client:
        yield client


def call(api: TestClient, method: str, path: str, body: Any = None) -> Any:
    return api.request(method, f"{PREFIX}{path}", json=body)


def test_wrong_key_is_401(api: TestClient) -> None:
    response = api.get(f"{PREFIX}/offers", headers={"Api-Key": "nope"})
    assert response.status_code == 401
    assert response.json() == {"error": "Unauthorized"}


def test_created_campaign_gets_an_alias_domain_and_group(api: TestClient) -> None:
    body = call(api, "POST", "/campaigns", {"name": "x", "domain_id": 1813, "group_id": 10332})
    assert re.fullmatch(r"[0-9a-f]{8}", body.json()["alias"])
    assert body.json()["domain"] == "https://kt-fake.test/"
    assert body.json()["group"] == "FORTESTS"


@pytest.mark.parametrize(
    ("path", "body", "error"),
    [
        ("/campaigns", {}, "name: field required"),
        ("/campaigns", {"name": "x", "domain_id": 1}, "domain_id: domain 1 does not exist"),
        ("/streams", {"campaign_id": SEED_CAMPAIGN_ID}, "name: field required"),
    ],
)
def test_validation_errors_are_406(api: TestClient, path: str, body: Any, error: str) -> None:
    response = call(api, "POST", path, body)
    assert response.status_code == 406
    assert response.json() == {"error": error}


def test_put_offers_replaces_the_list_and_keeps_link_ids(api: TestClient) -> None:
    before = {
        o["offer_id"]: o["id"]
        for o in call(api, "GET", "/campaigns/646/streams").json()[1]["offers"]
    }
    response = call(
        api,
        "PUT",
        "/streams/1172",
        {"offers": [{"offer_id": 18002, "share": 60}, {"offer_id": 18010, "share": 40}]},
    )
    after = {o["offer_id"]: o["id"] for o in response.json()["offers"]}
    assert set(after) == {18002, 18010}
    assert after[18002] == before[18002]
    assert after[18010] not in before.values()
    assert response.json()["filters"] == []
    assert response.json()["name"] == "Flow 2"


@pytest.mark.parametrize(
    ("offer", "error"),
    [
        ({"offer_id": 99999999, "share": 100}, "offers: offer 99999999 does not exist"),
        (
            {"offer_id": 18001, "share": 100, "state": "weird"},
            "offer.state: 'weird' is not one of ['active', 'disabled']",
        ),
    ],
)
def test_bad_offer_links_are_406(api: TestClient, offer: Any, error: str) -> None:
    response = call(api, "PUT", "/streams/1172", {"offers": [offer]})
    assert response.status_code == 406
    assert response.json() == {"error": error}


def test_deleted_campaign_is_gone_with_its_streams(api: TestClient) -> None:
    assert call(api, "DELETE", f"/campaigns/{SEED_CAMPAIGN_ID}").status_code == 200
    assert call(api, "GET", f"/campaigns/{SEED_CAMPAIGN_ID}").json() == {
        "error": "Campaign not found"
    }
    assert call(api, "GET", f"/campaigns/{SEED_CAMPAIGN_ID}/streams").status_code == 404
    assert call(api, "GET", "/campaigns").json() == []
    assert call(api, "PUT", "/streams/1172", {"offers": []}).status_code == 404


def test_stream_needs_only_campaign_id_and_name(api: TestClient) -> None:
    body = {"campaign_id": SEED_CAMPAIGN_ID, "name": "Bare"}
    response = call(api, "POST", "/streams", body)
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "Bare"


def test_requests_are_recorded_and_faults_fire_once(api: TestClient, kt: FakeKeitaro) -> None:
    kt.fail_next("GET", "/domains", status=500, error="boom")
    assert call(api, "GET", "/domains").json() == {"error": "boom"}
    assert call(api, "GET", "/domains").status_code == 200
    call(api, "GET", "/groups?type=campaigns")
    assert [(c.method, c.path, c.query) for c in kt.requests] == [
        ("GET", "/domains", {}),
        ("GET", "/domains", {}),
        ("GET", "/groups", {"type": "campaigns"}),
    ]


def test_seed_has_about_30_offers_and_the_video_campaign(kt: FakeKeitaro) -> None:
    assert len(kt.offers) == 30
    assert all(
        re.fullmatch(r"\d+ .+ \[[A-Z]+-[A-Z]{2}-[A-Z]+\] \[pl es -\]", o["name"])
        for o in kt.offers.values()
    )
    flow1, flow2 = kt.campaign_streams(SEED_CAMPAIGN_ID)
    assert flow1["filters"][0]["payload"] == ["AU"]
    assert flow1["action_payload"] == "https://google.com"
    assert [(o["offer_id"], o["share"]) for o in flow2["offers"]] == [
        (18001, 34),
        (18002, 33),
        (18003, 33),
    ]
