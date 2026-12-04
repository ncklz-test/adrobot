"""Part 1: create a Keitaro campaign and its two streams from a name, a geo list and an offer."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from adrobot import catalog
from adrobot.config import Settings
from adrobot.editor import next_seq
from adrobot.errors import FieldError
from adrobot.geo import parse_geo
from adrobot.keitaro import JSONObject, KeitaroClient, KeitaroError
from adrobot.models import ACTIVE, Campaign, Stream, StreamOffer

NAME_MAX_LENGTH = 200
GEO_REDIRECT_URL = "https://google.com"

_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*://")


@dataclass(frozen=True)
class Created:
    campaign: Campaign
    url: str | None


def create_campaign(
    session: Session,
    client: KeitaroClient,
    settings: Settings,
    now: datetime,
    *,
    name: str,
    geo: str,
    offer_id: int,
) -> Created:
    """Create the campaign and its two streams in Keitaro, then store them as published.

    If a stream cannot be created, the campaign is deleted in Keitaro again.
    The caller commits the session.
    """
    name, codes = _validate(name, geo)
    names = {
        "KEITARO_DOMAIN": settings.keitaro_domain,
        "KEITARO_GROUP": settings.keitaro_group,
        "KEITARO_SOURCE": settings.keitaro_source,
    }
    for variable, value in names.items():
        if not value:
            raise KeitaroError(
                None, f"{variable} is empty; set it to a name or an ID that exists in Keitaro"
            )
    if catalog.find_active(session, client, offer_id, now) is None:
        raise FieldError({"offer_id": f"Offer {offer_id} is not an active offer in Keitaro"})

    domain = _find(client.list_domains(), "KEITARO_DOMAIN", settings.keitaro_domain, _host)
    group = _find(client.list_campaign_groups(), "KEITARO_GROUP", settings.keitaro_group)
    source = _find(client.list_traffic_sources(), "KEITARO_SOURCE", settings.keitaro_source)

    created = client.create_campaign(
        {
            "name": name,
            "type": "position",
            "state": "active",
            "domain_id": domain["id"],
            "group_id": group["id"],
            "traffic_source_id": source["id"],
        }
    )
    campaign_id = created.get("id")
    if not isinstance(campaign_id, int):
        raise KeitaroError(None, "Keitaro did not return the ID of the new campaign")

    geo_payload: JSONObject = {
        "campaign_id": campaign_id,
        "name": f"Geo {', '.join(codes)} → Google",
        "type": "regular",
        "position": 1,
        "state": "active",
        "schema": "redirect",
        "action_type": "http",
        "action_payload": GEO_REDIRECT_URL,
        "collect_clicks": True,
        "filter_or": False,
        "filters": [{"name": "country", "mode": "accept", "payload": codes}],
    }
    offers_payload: JSONObject = {
        "campaign_id": campaign_id,
        "name": "Offers",
        "type": "regular",
        "position": 2,
        "state": "active",
        "schema": "landings",
        "action_type": "http",
        "collect_clicks": True,
        "offers": [{"offer_id": offer_id, "share": 100, "state": "active"}],
    }
    try:
        geo_stream = _stream(client.create_stream(geo_payload), geo_payload)
        offers_stream = _stream(client.create_stream(offers_payload), offers_payload)
    except KeitaroError as exc:
        raise _undo_campaign(client, campaign_id, exc) from exc

    campaign = session.get(Campaign, campaign_id) or Campaign(id=campaign_id)
    campaign.name = str(created.get("name") or name)
    campaign.alias = str(created.get("alias") or "")
    campaign.streams = [geo_stream, offers_stream]
    session.add(campaign)
    offers_stream.links.append(
        StreamOffer(
            offer_id=offer_id,
            share=100,
            status=ACTIVE,
            pinned=False,
            kt_state=ACTIVE,
            published_status=ACTIVE,
            published_share=100,
            activated_seq=next_seq(session),
        )
    )
    session.flush()
    return Created(campaign, _campaign_url(created, domain))


def _validate(name: str, geo: str) -> tuple[str, list[str]]:
    errors: dict[str, str] = {}
    name = name.strip()
    if not name:
        errors["name"] = "Enter a campaign name"
    elif len(name) > NAME_MAX_LENGTH:
        errors["name"] = f"The name is longer than {NAME_MAX_LENGTH} characters"
    codes: list[str] = []
    try:
        codes = parse_geo(geo)
    except ValueError as exc:
        errors["geo"] = str(exc)
    if errors:
        raise FieldError(errors)
    return name, codes


def _host(value: str) -> str:
    """A domain without scheme, slashes and case: ``https://A.example/`` -> ``a.example``."""
    return _SCHEME.sub("", value.strip().lower()).strip("/")


def _find(
    items: list[JSONObject],
    variable: str,
    wanted: str,
    normalise: Callable[[str], str] = str,
) -> JSONObject:
    """The first item with an ID whose ID equals ``wanted`` or whose ``name`` matches it
    (after ``normalise``): a setting names an item by its ID or by its name."""
    for item in items:
        item_id = item.get("id")
        if not isinstance(item_id, int):
            continue
        if str(item_id) == wanted or normalise(str(item.get("name", ""))) == normalise(wanted):
            return item
    raise KeitaroError(None, f"{variable} '{wanted}' was not found in Keitaro")


def _stream(response: JSONObject, sent: JSONObject) -> Stream:
    stream_id = response.get("id")
    if not isinstance(stream_id, int):
        raise KeitaroError(None, "Keitaro did not return the ID of the new stream")
    position = response.get("position")
    return Stream(
        id=stream_id,
        name=str(response.get("name") or sent["name"]),
        type=str(response.get("type") or sent["type"]),
        position=position if isinstance(position, int) else sent["position"],
        schema=str(response.get("schema") or sent["schema"]),
    )


def _undo_campaign(client: KeitaroClient, campaign_id: int, cause: KeitaroError) -> KeitaroError:
    """A stream failed: delete the half-made campaign; say so, or name it when that fails too."""
    try:
        client.delete_campaign(campaign_id)
    except KeitaroError as exc:
        return KeitaroError(
            cause.status,
            f"Could not create the streams: {cause.message}. Deleting campaign {campaign_id} "
            f"failed too ({exc.message}); campaign {campaign_id} is left in Keitaro, "
            "delete it there.",
        )
    return KeitaroError(
        cause.status,
        f"Could not create the streams: {cause.message}. "
        f"Campaign {campaign_id} was deleted in Keitaro.",
    )


def _campaign_url(created: JSONObject, domain: JSONObject) -> str | None:
    """The campaign link: ``domain`` from the response (with scheme) + ``/`` + alias."""
    alias = created.get("alias")
    if not isinstance(alias, str) or not alias:
        return None
    base = created.get("domain")
    if isinstance(base, str) and base:
        return f"{base.rstrip('/')}/{alias}"
    return f"https://{_host(str(domain.get('name', '')))}/{alias}"
