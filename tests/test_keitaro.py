"""The Keitaro client: its endpoints, how it reads errors, lenient parsing, masking the API key."""

from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest
from conftest import FakeKeitaroTransport, make_settings
from fake_keitaro import API_KEY, FakeKeitaro

from adrobot.keitaro import TIMEOUT_SECONDS, KeitaroClient, KeitaroError, make_http_client

SECRET = "secret-key-123"


@pytest.fixture
def kt_client(tmp_path: Path, kt: FakeKeitaro) -> Iterator[KeitaroClient]:
    client = KeitaroClient(make_http_client(make_settings(tmp_path), FakeKeitaroTransport(kt)))
    yield client
    client.close()


def mock_client(
    tmp_path: Path, handler: Callable[[httpx.Request], httpx.Response]
) -> KeitaroClient:
    settings = make_settings(tmp_path, keitaro_api_key=SECRET)
    return KeitaroClient(make_http_client(settings, httpx.MockTransport(handler)))


def failing(tmp_path: Path, response: httpx.Response) -> KeitaroError:
    client = mock_client(tmp_path, lambda _request: response)
    with pytest.raises(KeitaroError) as caught:
        client.list_offers()
    client.close()
    assert SECRET not in caught.value.message
    return caught.value


def test_rule1_requests_go_to_admin_api_v1_with_the_api_key_header(tmp_path: Path) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=[])

    client = mock_client(tmp_path, handler)
    client.list_campaigns()
    client.close()
    assert str(seen[0].url) == "http://kt-fake.test/admin_api/v1/campaigns"
    assert seen[0].headers["Api-Key"] == SECRET
    assert seen[0].headers["Accept"] == "application/json"


def test_rule6b_timeout_is_15_seconds(tmp_path: Path) -> None:
    http = make_http_client(make_settings(tmp_path))
    assert http.timeout == httpx.Timeout(TIMEOUT_SECONDS)
    assert TIMEOUT_SECONDS == 15.0
    http.close()


def test_rule6a_each_method_calls_its_endpoint(kt: FakeKeitaro, kt_client: KeitaroClient) -> None:
    kt_client.list_campaigns()
    kt_client.get_campaign(646)
    kt_client.list_streams(646)
    kt_client.list_offers()
    kt_client.list_domains()
    kt_client.list_campaign_groups()
    kt_client.list_traffic_sources()
    created = kt_client.create_campaign({"name": "x"})
    stream = kt_client.create_stream(
        {
            "campaign_id": created["id"],
            "name": "s",
            "type": "regular",
            "schema": "landings",
            "action_type": "http",
        }
    )
    kt_client.update_stream(stream["id"], {"offers": []})
    kt_client.delete_campaign(created["id"])
    assert [(c.method, c.path, c.query) for c in kt.requests] == [
        ("GET", "/campaigns", {}),
        ("GET", "/campaigns/646", {}),
        ("GET", "/campaigns/646/streams", {}),
        ("GET", "/offers", {}),
        ("GET", "/domains", {}),
        ("GET", "/groups", {"type": "campaigns"}),
        ("GET", "/traffic_sources", {}),
        ("POST", "/campaigns", {}),
        ("POST", "/streams", {}),
        ("PUT", f"/streams/{stream['id']}", {}),
        ("DELETE", f"/campaigns/{created['id']}", {}),
    ]


def test_rule6b_401_means_bad_key_or_api_unavailable(tmp_path: Path, kt: FakeKeitaro) -> None:
    settings = make_settings(tmp_path, keitaro_api_key="wrong-key")
    client = KeitaroClient(make_http_client(settings, FakeKeitaroTransport(kt)))
    with pytest.raises(KeitaroError) as caught:
        client.list_offers()
    client.close()
    assert caught.value.status == 401
    assert "rejected the API key" in caught.value.message
    assert "Unauthorized" in caught.value.message
    assert "wrong-key" not in caught.value.message


def test_rule6b_402_means_bad_key_or_api_unavailable(tmp_path: Path) -> None:
    error = failing(tmp_path, httpx.Response(402, json={"error": "Not available"}))
    assert error.status == 402
    assert "Admin API is not available" in error.message


def test_rule6b_error_text_comes_from_the_error_string(
    kt: FakeKeitaro, kt_client: KeitaroClient
) -> None:
    with pytest.raises(KeitaroError) as caught:
        kt_client.get_campaign(999)
    assert caught.value.status == 404
    assert caught.value.message == "Keitaro error (HTTP 404): Campaign not found"


def test_rule6b_2xx_with_an_error_key_is_an_error(tmp_path: Path) -> None:
    error = failing(
        tmp_path,
        httpx.Response(200, json={"error": "Param 'name' is required", "stacktrace": None}),
    )
    assert error.status == 200
    assert "Param 'name' is required" in error.message


def test_rule6b_error_text_from_detail_messages(tmp_path: Path) -> None:
    body = {"detail": [{"loc": ["query", "x"], "msg": "bad x"}, {"msg": "bad y"}]}
    error = failing(tmp_path, httpx.Response(422, json=body))
    assert error.message == "Keitaro error (HTTP 422): bad x; bad y"


def test_rule6b_error_text_from_a_field_map(tmp_path: Path) -> None:
    body = {"name": ["Name has already used"], "alias": ["Too short", "Bad chars"]}
    error = failing(tmp_path, httpx.Response(406, json=body))
    assert error.message == (
        "Keitaro error (HTTP 406): name: Name has already used; alias: Too short, Bad chars"
    )


def test_rule6b_5xx_means_tracker_unavailable(tmp_path: Path) -> None:
    error = failing(tmp_path, httpx.Response(503, text="<html>Bad gateway</html>"))
    assert error.status == 503
    assert error.message.startswith("Keitaro tracker is unavailable (HTTP 503")


def test_rule6b_timeout_means_tracker_unavailable(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    client = mock_client(tmp_path, handler)
    with pytest.raises(KeitaroError) as caught:
        client.list_offers()
    client.close()
    assert caught.value.status is None
    assert "unavailable" in caught.value.message
    assert "timed out" in caught.value.message


def test_rule6b_network_error_means_tracker_unavailable(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    client = mock_client(tmp_path, handler)
    with pytest.raises(KeitaroError) as caught:
        client.list_offers()
    client.close()
    assert caught.value.status is None
    assert caught.value.message == "Keitaro tracker is unavailable: connection refused"


def test_ac7_api_key_echoed_by_keitaro_is_masked(tmp_path: Path) -> None:
    error = failing(tmp_path, httpx.Response(400, json={"error": f"Key {SECRET} is invalid"}))
    assert error.message == "Keitaro error (HTTP 400): Key *** is invalid"


def test_ac7_api_key_at_the_cut_of_a_text_error_is_masked_whole(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # A non-JSON page echoing the key across the 200-character cut of the error text.
    page = "x" * 180 + f" Api-Key: {SECRET} rejected by gateway"
    error = failing(tmp_path, httpx.Response(400, text=page))
    assert "Api-Key: ***" in error.message
    assert SECRET[:8] not in error.message
    assert SECRET[:8] not in caplog.text


def test_ac7_api_key_in_a_network_error_is_masked(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"proxy said {SECRET}", request=request)

    client = mock_client(tmp_path, handler)
    with pytest.raises(KeitaroError) as caught:
        client.list_offers()
    client.close()
    assert SECRET not in caught.value.message


def test_rule6d_unknown_fields_and_junk_items_are_ignored(tmp_path: Path) -> None:
    body = [{"id": 1, "name": "a", "extra": {"x": 1}}, "junk", 7, {"id": 2}]
    client = mock_client(tmp_path, lambda _request: httpx.Response(200, json=body))
    assert client.list_offers() == [{"id": 1, "name": "a", "extra": {"x": 1}}, {"id": 2}]
    client.close()


def test_rule6d_a_list_where_an_object_is_expected_is_an_error(tmp_path: Path) -> None:
    client = mock_client(tmp_path, lambda _request: httpx.Response(200, json=[]))
    with pytest.raises(KeitaroError, match="unexpected response"):
        client.get_campaign(1)
    client.close()


def test_rule6d_a_non_json_success_is_an_error_except_for_delete(tmp_path: Path) -> None:
    client = mock_client(tmp_path, lambda _request: httpx.Response(200, text="OK"))
    with pytest.raises(KeitaroError, match="non-JSON"):
        client.list_offers()
    client.delete_campaign(1)
    client.close()


def test_fake_keitaro_uses_a_fixed_fake_key() -> None:
    assert API_KEY == "fake-key"
