"""Keitaro Admin API v1 client.

The target tracker logs every call, so the client sends no probing requests and has only these
endpoints: ``GET /campaigns``, ``POST /campaigns``, ``GET /campaigns/{id}``,
``DELETE /campaigns/{id}``, ``GET /campaigns/{id}/streams``, ``POST /streams``,
``PUT /streams/{id}``, ``GET /offers``, ``GET /domains``, ``GET /groups?type=campaigns`` and
``GET /traffic_sources``.

A call fails on a non-2xx response and on a 2xx one whose body has an ``error`` key.
Responses are returned as plain JSON objects and read leniently by the callers.
"""

import logging
from typing import Any

import httpx

from adrobot.config import Settings

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 15.0

JSONObject = dict[str, Any]


class KeitaroError(Exception):
    """A failed Keitaro call. ``status`` is None for timeouts and network errors.

    The message never contains the API key.
    """

    def __init__(self, status: int | None, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class KeitaroNotConfiguredError(Exception):
    """KEITARO_URL or KEITARO_API_KEY is empty; the API answers 503."""

    def __init__(self) -> None:
        super().__init__(
            "Keitaro is not configured: set KEITARO_URL and KEITARO_API_KEY in .env "
            "and restart the backend"
        )


def make_http_client(
    settings: Settings, transport: httpx.BaseTransport | None = None
) -> httpx.Client:
    return httpx.Client(
        base_url=settings.keitaro_api_base,
        headers={
            "Api-Key": settings.keitaro_api_key.get_secret_value(),
            "Accept": "application/json",
        },
        timeout=TIMEOUT_SECONDS,
        transport=transport,
    )


class KeitaroClient:
    """One method per endpoint listed in the module docstring, over an injected ``httpx.Client``.

    The client must carry the base URL ``{KEITARO_URL}/admin_api/v1`` and the ``Api-Key`` header
    (see ``make_http_client``).
    """

    def __init__(self, http: httpx.Client) -> None:
        self._http = http
        self._secret = http.headers.get("Api-Key", "")

    def close(self) -> None:
        self._http.close()

    def list_campaigns(self) -> list[JSONObject]:
        return self._list(self._call("GET", "/campaigns"))

    def get_campaign(self, campaign_id: int) -> JSONObject:
        return self._object(self._call("GET", f"/campaigns/{campaign_id}"))

    def create_campaign(self, payload: JSONObject) -> JSONObject:
        return self._object(self._call("POST", "/campaigns", json=payload))

    def delete_campaign(self, campaign_id: int) -> None:
        self._call("DELETE", f"/campaigns/{campaign_id}", expect_json=False)

    def list_streams(self, campaign_id: int) -> list[JSONObject]:
        return self._list(self._call("GET", f"/campaigns/{campaign_id}/streams"))

    def create_stream(self, payload: JSONObject) -> JSONObject:
        return self._object(self._call("POST", "/streams", json=payload))

    def update_stream(self, stream_id: int, payload: JSONObject) -> JSONObject:
        return self._object(self._call("PUT", f"/streams/{stream_id}", json=payload))

    def list_offers(self) -> list[JSONObject]:
        return self._list(self._call("GET", "/offers"))

    def list_domains(self) -> list[JSONObject]:
        return self._list(self._call("GET", "/domains"))

    def list_campaign_groups(self) -> list[JSONObject]:
        return self._list(self._call("GET", "/groups", params={"type": "campaigns"}))

    def list_traffic_sources(self) -> list[JSONObject]:
        return self._list(self._call("GET", "/traffic_sources"))

    def _call(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        json: JSONObject | None = None,
        expect_json: bool = True,
    ) -> Any:
        try:
            response = self._http.request(method, path, params=params, json=json)
        except httpx.TimeoutException as exc:
            raise self._error(
                None, "Keitaro tracker is unavailable: the request timed out"
            ) from exc
        except httpx.HTTPError as exc:
            raise self._error(None, f"Keitaro tracker is unavailable: {exc}") from exc
        logger.info("Keitaro %s %s -> %s", method, path, response.status_code)

        body = _json_or_none(response)
        status = response.status_code
        if not response.is_success or (isinstance(body, dict) and "error" in body):
            # Mask before _describe_failure cuts the text: a cut key would escape the mask.
            text = self._mask(response.text)
            raise self._error(status, _describe_failure(status, body, text))
        if expect_json and body is None:
            raise self._error(status, f"Keitaro returned a non-JSON response (HTTP {status})")
        return body

    def _mask(self, text: str) -> str:
        return text.replace(self._secret, "***") if self._secret else text

    def _error(self, status: int | None, message: str) -> KeitaroError:
        message = self._mask(message)
        logger.warning("Keitaro call failed: %s", message)
        return KeitaroError(status, message)

    def _list(self, body: Any) -> list[JSONObject]:
        if not isinstance(body, list):
            raise self._error(None, "Keitaro returned an unexpected response (expected a list)")
        return [item for item in body if isinstance(item, dict)]

    def _object(self, body: Any) -> JSONObject:
        if not isinstance(body, dict):
            raise self._error(None, "Keitaro returned an unexpected response (expected an object)")
        return body


def _json_or_none(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def _describe_failure(status: int, body: Any, text: str) -> str:
    detail = _error_text(body) or text.strip()[:200] or "no details"
    if status in (401, 402):
        return (
            "Keitaro rejected the API key or the Admin API is not available "
            f"(HTTP {status}: {detail})"
        )
    if status >= 500:
        return f"Keitaro tracker is unavailable (HTTP {status}: {detail})"
    return f"Keitaro error (HTTP {status}): {detail}"


def _error_text(body: Any) -> str:
    """Keitaro's error text: ``error`` (string), ``detail[].msg`` or a field -> messages map."""
    if not isinstance(body, dict):
        return ""
    error = body.get("error")
    if isinstance(error, str):
        return error
    if error is not None:
        return str(error)
    detail = body.get("detail")
    if isinstance(detail, list):
        return "; ".join(str(item.get("msg")) for item in detail if isinstance(item, dict))
    if isinstance(detail, str):
        return detail
    parts = []
    for field, messages in body.items():
        if isinstance(messages, list):
            parts.append(f"{field}: {', '.join(str(m) for m in messages)}")
        elif isinstance(messages, str):
            parts.append(f"{field}: {messages}")
    return "; ".join(parts)
