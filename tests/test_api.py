"""The HTTP API around the parts: health, config, running without Keitaro settings, the API key
never leaving the backend, offer search, the frontend and the CSRF / DNS-rebinding guards."""

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
from conftest import AppFactory, FakeClock, SlowTransport
from fake_keitaro import API_KEY, SEED_CAMPAIGN_ID, FakeKeitaro
from fastapi.testclient import TestClient


def test_health(client: TestClient) -> None:
    assert client.get("/api/health").json() == {"status": "ok"}


def test_config_when_keitaro_is_configured(client: TestClient) -> None:
    assert client.get("/api/config").json() == {
        "keitaro_configured": True,
        "keitaro_admin_url": "http://kt-fake.test/admin",
    }


# --- without KEITARO_URL / KEITARO_API_KEY ---------------------------------------------------


@pytest.fixture
def unconfigured(make_client: AppFactory) -> TestClient:
    return make_client(keitaro_url="", keitaro_api_key="")


def test_ac8_app_starts_without_keitaro_settings(unconfigured: TestClient) -> None:
    assert unconfigured.get("/api/health").json() == {"status": "ok"}
    assert unconfigured.get("/api/config").json() == {
        "keitaro_configured": False,
        "keitaro_admin_url": None,
    }


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/api/offers?q=x", None),
        ("GET", "/api/campaigns", None),
        ("POST", "/api/campaigns", {"name": "n", "geo": "AU", "offer_id": 18001}),
        ("POST", f"/api/campaigns/{SEED_CAMPAIGN_ID}/fetch", None),
        ("POST", "/api/streams/1172/push", None),
    ],
)
def test_ac8_keitaro_routes_answer_503(
    unconfigured: TestClient, kt: FakeKeitaro, method: str, path: str, body: object
) -> None:
    response = unconfigured.request(method, path, json=body)
    assert response.status_code == 503
    assert "KEITARO_URL" in response.json()["detail"]
    assert kt.requests == []


def test_ac8_key_without_url_is_not_configured(make_client: AppFactory) -> None:
    client = make_client(keitaro_url="")
    assert client.get("/api/config").json()["keitaro_configured"] is False
    assert client.get("/api/campaigns").status_code == 503


def test_ac8_local_routes_work_without_keitaro(unconfigured: TestClient) -> None:
    assert unconfigured.get(f"/api/campaigns/{SEED_CAMPAIGN_ID}").status_code == 404
    assert unconfigured.post("/api/streams/1172/cancel").status_code == 404


# --- the API key never leaves the backend ----------------------------------------------------


def test_ac7_api_key_is_in_no_response(
    make_client: AppFactory, kt: FakeKeitaro, caplog: pytest.LogCaptureFixture
) -> None:
    client = make_client()
    leaks = [f"Api-Key {API_KEY} is not allowed here"] * 2
    kt.fail_next("GET", "/campaigns", status=400, error=leaks[0])
    kt.fail_next("POST", "/streams", status=500, error=leaks[1])
    kt.fail_next("DELETE", "/campaigns/647", status=401, error=f"bad key {API_KEY}")
    responses = [
        client.get("/api/health"),
        client.get("/api/config"),
        client.get("/api/campaigns"),
        client.get("/api/campaigns"),
        client.get("/api/offers?q=hair"),
        client.post("/api/campaigns", json={"name": "n", "geo": "AU", "offer_id": 18001}),
        client.post("/api/campaigns", json={"name": "n", "geo": "AU", "offer_id": 18001}),
        client.post("/api/campaigns", json={"name": "", "geo": "XX", "offer_id": 1}),
        client.post(f"/api/campaigns/{SEED_CAMPAIGN_ID}/fetch"),
        client.get(f"/api/campaigns/{SEED_CAMPAIGN_ID}"),
        client.post("/api/streams/1172/offers", json={"offer_id": 18010}),
        client.post("/api/streams/1172/push"),
        client.post("/api/streams/1172/push"),
        client.post("/api/campaigns/999/fetch"),
        client.get("/openapi.json"),
    ]
    wrong_key = make_client(keitaro_api_key="another-secret-key")
    responses.append(wrong_key.get("/api/campaigns"))

    assert {r.status_code for r in responses} >= {200, 201, 409, 422, 502}
    for response in responses:
        assert API_KEY not in response.text
        assert "another-secret-key" not in response.text
    assert "***" in responses[2].text
    assert API_KEY not in caplog.text


def test_ac7_api_key_at_the_cut_of_a_text_error_is_masked_whole(
    make_client: AppFactory, caplog: pytest.LogCaptureFixture
) -> None:
    key = "k3y-0123456789abcdef0123456789abcdef"
    # A non-JSON gateway page echoing the key across the 200-character cut of the error text.
    page = "x" * 175 + f" Api-Key: {key} rejected by gateway"
    transport = httpx.MockTransport(lambda _request: httpx.Response(400, text=page))
    client = make_client(keitaro_api_key=key, transport=transport)
    response = client.get("/api/campaigns")
    assert response.status_code == 502
    assert "Api-Key: ***" in response.json()["detail"]
    assert key[:8] not in response.text
    assert key[:8] not in caplog.text


# --- offer search over the cached catalog ----------------------------------------------------


def test_rule6c_empty_query_lists_the_first_20_active_offers(
    client: TestClient, kt: FakeKeitaro
) -> None:
    body = client.get("/api/offers").json()
    assert [o["id"] for o in body] == list(range(18001, 18021))
    assert body[0] == {"id": 18001, "name": kt.offers[18001]["name"]}


def test_rule7_search_by_exact_id_or_name_substring(client: TestClient) -> None:
    assert [o["id"] for o in client.get("/api/offers?q=18005").json()] == [18005]
    hair = client.get("/api/offers", params={"q": "hair"}).json()
    assert [o["id"] for o in hair] == [18001, 18020]
    assert all("[HAIR-" in o["name"] for o in hair)


def test_rule7_exact_id_comes_before_name_matches(client: TestClient, kt: FakeKeitaro) -> None:
    kt.offers[18001]["name"] = "Mentions 18030 in its name"
    ids = [o["id"] for o in client.get("/api/offers?q=18030").json()]
    assert ids == [18030, 18001]


def test_rule6c_search_shows_only_active_offers(client: TestClient, kt: FakeKeitaro) -> None:
    kt.offers[18002]["state"] = "disabled"
    del kt.offers[18003]
    ids = [o["id"] for o in client.get("/api/offers").json()]
    assert 18002 not in ids
    assert 18003 not in ids


def test_rule6c_catalog_is_fetched_at_most_once_per_60_seconds(
    client: TestClient, kt: FakeKeitaro, clock: FakeClock
) -> None:
    client.get("/api/offers?q=a")
    clock.advance(59)
    client.get("/api/offers?q=b")
    assert len(kt.calls("GET", "/offers")) == 1
    clock.advance(1)
    client.get("/api/offers?q=c")
    assert len(kt.calls("GET", "/offers")) == 2


def test_rule6c_offer_missing_from_the_cache_triggers_a_refresh(
    client: TestClient, kt: FakeKeitaro
) -> None:
    client.get("/api/offers")
    kt.offers[18999] = {**kt.offers[18001], "id": 18999, "name": "18999 Fresh offer"}
    client.post(f"/api/campaigns/{SEED_CAMPAIGN_ID}/fetch")
    response = client.post("/api/streams/1172/offers", json={"offer_id": 18999})
    assert response.status_code == 200
    assert len(kt.calls("GET", "/offers")) == 2
    assert client.get("/api/offers?q=fresh").json() == [{"id": 18999, "name": "18999 Fresh offer"}]


def test_rule6c_concurrent_searches_on_a_cold_cache_fetch_the_catalog_once(
    make_client: AppFactory, kt: FakeKeitaro
) -> None:
    client = make_client(transport=SlowTransport(kt))
    queries = ["a", "b", "c", "d"]
    start = threading.Barrier(len(queries))

    def search(query: str) -> int:
        start.wait()
        return client.get("/api/offers", params={"q": query}).status_code

    with ThreadPoolExecutor(len(queries)) as pool:
        statuses = list(pool.map(search, queries))
    assert statuses == [200] * len(queries)
    assert len(kt.calls("GET", "/offers")) == 1


# --- the built frontend ----------------------------------------------------------------------


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>adrobot</html>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("outside dist", encoding="utf-8")
    return dist


def test_ac10_frontend_is_served_with_an_spa_fallback(make_client: AppFactory, dist: Path) -> None:
    client = make_client(frontend_dist=dist)
    assert client.get("/").text == "<html>adrobot</html>"
    assert client.get("/campaigns/646").text == "<html>adrobot</html>"
    assert client.get("/assets/app.js").text == "console.log(1)"
    assert client.get("/%2e%2e/secret.txt").text == "<html>adrobot</html>"
    assert client.get("/api/health").json() == {"status": "ok"}
    missing = client.get("/api/nope")
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Not Found"}


def test_ac10_spa_fallback_never_touches_paths_outside_the_dist(
    make_client: AppFactory, dist: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = make_client(frontend_dist=dist)
    root = dist.resolve()
    escaped: list[str] = []
    real_resolve, real_is_file = Path.resolve, Path.is_file

    def inside(path: Path) -> bool:
        if Path(os.path.normpath(path)).is_relative_to(root):
            return True
        escaped.append(str(path))
        return False

    # On Windows, resolving \\host\share opens an SMB connection: never pass such paths on.
    monkeypatch.setattr(
        Path, "resolve", lambda self, *a, **k: real_resolve(self, *a, **k) if inside(self) else self
    )
    monkeypatch.setattr(
        Path,
        "is_file",
        lambda self, *a, **k: real_is_file(self, *a, **k) if inside(self) else False,
    )
    for url in [
        "/%5c%5chost%5cshare%5cx",
        "/..%2f..%2fpyproject.toml",
        "/C:%5cWindows%5cwin.ini",
        "http://127.0.0.1///host/share/x",
    ]:
        assert client.get(url).text == "<html>adrobot</html>", url
    assert client.get("/assets/app.js").text == "console.log(1)"
    assert client.get("/api/health").json() == {"status": "ok"}
    assert escaped == []


def test_ac10_without_a_build_only_the_api_is_served(client: TestClient) -> None:
    assert client.get("/").status_code == 404
    assert client.get("/api/health").status_code == 200


# --- CSRF and DNS rebinding ------------------------------------------------------------------


@pytest.mark.parametrize("content_type", ["text/plain", "application/x-www-form-urlencoded", None])
def test_post_without_json_content_type_is_415_and_reaches_no_keitaro(
    client: TestClient, kt: FakeKeitaro, content_type: str | None
) -> None:
    client.post(f"/api/campaigns/{SEED_CAMPAIGN_ID}/fetch")
    assert client.post("/api/streams/1172/offers/18002/remove").json()["dirty"] is True
    kt.requests.clear()
    # A request any web page can send cross-site without a CORS preflight.
    del client.headers["Content-Type"]
    headers = {"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"}
    if content_type is not None:
        headers["Content-Type"] = content_type
    response = client.post("/api/streams/1172/push", headers=headers)
    assert response.status_code == 415
    assert response.json() == {"detail": "Content-Type must be application/json"}
    assert kt.requests == []
    json_type = {"Content-Type": "application/json; charset=utf-8"}
    assert client.post("/api/streams/1172/push", headers=json_type).status_code == 200


def test_requests_for_a_foreign_host_are_400(client: TestClient, kt: FakeKeitaro) -> None:
    # DNS rebinding: a hostile name resolving to 127.0.0.1 keeps its own Host header.
    assert client.get("/api/campaigns", headers={"Host": "evil.example"}).status_code == 400
    assert kt.requests == []
    for host in ["localhost:8000", "127.0.0.1:8000", "[::1]:8000", "localhost:5173"]:
        assert client.get("/api/health", headers={"Host": host}).status_code == 200, host


def test_api_requests_a_browser_marks_cross_site_are_403(
    client: TestClient, kt: FakeKeitaro
) -> None:
    # e.g. <img src="http://127.0.0.1:8000/api/campaigns"> on another site: a GET that would
    # otherwise reach Keitaro and show up in its call log.
    response = client.get("/api/campaigns", headers={"Sec-Fetch-Site": "cross-site"})
    assert response.status_code == 403
    assert response.json() == {"detail": "Cross-site requests are not allowed"}
    assert kt.requests == []
    # The app's own pages (same-origin, also through the Vite proxy) and curl (no header) pass.
    assert (
        client.get("/api/campaigns", headers={"Sec-Fetch-Site": "same-origin"}).status_code == 200
    )
    assert client.get("/api/campaigns").status_code == 200
