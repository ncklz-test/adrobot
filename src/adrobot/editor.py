"""Part 2: the campaign editor: Fetch, Add, Remove, Bring back, Pin, Push and Cancel.

Operations change the session and flush; the caller commits. Each returns the stream (or the
campaign) so the API can answer with its full state.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from adrobot import catalog
from adrobot.errors import ConflictError, FieldError, NotFoundError
from adrobot.keitaro import JSONObject, KeitaroClient
from adrobot.models import ACTIVE, DISABLED, REMOVED, Campaign, Stream, StreamOffer
from adrobot.shares import Slot, rebalance

LANDINGS = "landings"


# --- state for the API ------------------------------------------------------------------------


def has_offers(stream: Stream) -> bool:
    """A ``landings`` stream that has offer links (fetched from Keitaro or added)."""
    return stream.schema == LANDINGS and bool(stream.links)


def is_dirty(stream: Stream) -> bool:
    """Some link's status or share differs from what was last published.

    A link added since the last publication has no published values, so it always differs.
    """
    return any(
        (link.status, link.share) != (link.published_status, link.published_share)
        for link in stream.links
    )


def sorted_links(stream: Stream) -> list[StreamOffer]:
    """Editor row order: active by share (descending) then offer ID; removed last, by offer ID."""
    return sorted(
        stream.links,
        key=lambda link: (link.status != ACTIVE, -link.share, link.offer_id),
    )


def stream_state(stream: Stream) -> dict[str, Any]:
    offers = has_offers(stream)
    return {
        "id": stream.id,
        "name": stream.name,
        "type": stream.type,
        "position": stream.position,
        "has_offers": offers,
        "dirty": offers and is_dirty(stream),
        "offers": [_offer_state(link) for link in sorted_links(stream)] if offers else [],
    }


def _offer_state(link: StreamOffer) -> dict[str, Any]:
    return {
        "id": link.offer_id,
        "name": link.offer.name,
        "share": link.share,
        "pinned": link.pinned,
        "status": link.status,
        "state": link.kt_state,
    }


def campaign_state(campaign: Campaign, admin_url: str | None) -> dict[str, Any]:
    """``admin_url`` is ``{KEITARO_URL}/admin``; the result links to the campaign there."""
    streams = sorted(campaign.streams, key=lambda s: (s.position, s.id))
    return {
        "id": campaign.id,
        "name": campaign.name,
        "alias": campaign.alias,
        "keitaro_admin_url": (
            f"{admin_url}/#!/campaign.editor/{campaign.id}" if admin_url else None
        ),
        "streams": [stream_state(stream) for stream in streams],
    }


# --- reading and fetching ---------------------------------------------------------------------


def get_campaign(session: Session, campaign_id: int) -> Campaign:
    campaign = session.get(Campaign, campaign_id)
    if campaign is None:
        raise NotFoundError(
            f"Campaign {campaign_id} is not in the local database yet; fetch it from Keitaro"
        )
    return campaign


def fetch_campaign(
    session: Session, client: KeitaroClient, campaign_id: int, now: datetime
) -> Campaign:
    """Fetch streams from KT: make the database match the campaign's streams in Keitaro.

    Offer shares and link states are taken as they are in Keitaro (no rebalancing), offers gone
    from Keitaro become removed, unpublished edits are dropped, pins stay, and streams gone from
    Keitaro are deleted.
    """
    data = client.get_campaign(campaign_id)
    items = [item for item in client.list_streams(campaign_id) if isinstance(item.get("id"), int)]
    kt_links = {
        item["id"]: _kt_links(item) if item.get("schema") == LANDINGS else {} for item in items
    }
    catalog.ensure_known(
        session, client, {offer_id for links in kt_links.values() for offer_id in links}, now
    )

    campaign = session.get(Campaign, campaign_id)
    if campaign is None:
        campaign = Campaign(id=campaign_id, name="", alias="")
        session.add(campaign)
    campaign.name = str(data.get("name") or campaign.name or f"Campaign #{campaign_id}")
    campaign.alias = str(data.get("alias") or campaign.alias)

    seen: set[int] = set()
    for item in items:
        stream = session.get(Stream, item["id"]) or Stream(id=item["id"])
        session.add(stream)
        stream.campaign = campaign
        stream.name = str(item.get("name") or stream.name or "")
        stream.type = str(item.get("type") or stream.type or "")
        stream.position = _int(item.get("position"), stream.position or 0)
        stream.schema = str(item.get("schema") or "")
        _sync_links(session, stream, kt_links[item["id"]])
        seen.add(stream.id)
    for stream in list(campaign.streams):
        if stream.id not in seen:
            campaign.streams.remove(stream)
    session.flush()
    return campaign


def _kt_links(item: JSONObject) -> dict[int, tuple[int, str]]:
    """Offer ID -> (share, link state) of a Keitaro stream; the first link of an offer wins."""
    links: dict[int, tuple[int, str]] = {}
    raw = item.get("offers")
    for link in raw if isinstance(raw, list) else []:
        if not isinstance(link, dict):
            continue
        offer_id = link.get("offer_id")
        if not isinstance(offer_id, int) or offer_id in links:
            continue
        state = DISABLED if link.get("state") == DISABLED else ACTIVE
        links[offer_id] = (_int(link.get("share"), 0), state)
    return links


def _sync_links(session: Session, stream: Stream, kt_links: dict[int, tuple[int, str]]) -> None:
    if stream.schema != LANDINGS:
        stream.links.clear()
        return
    ours = {link.offer_id: link for link in stream.links}
    for offer_id, link in ours.items():
        if offer_id in kt_links:
            continue
        if link.published_status is None:
            stream.links.remove(link)  # never published, so never in Keitaro: drop it
        else:
            _publish(link, status=REMOVED, share=0)
            link.pinned = False
    seq = next_seq(session)
    for offer_id, (share, kt_state) in kt_links.items():
        link = ours.get(offer_id)
        if link is None:
            link = StreamOffer(offer_id=offer_id, pinned=False, activated_seq=seq)
            seq += 1
            stream.links.append(link)
        link.kt_state = kt_state
        _publish(link, status=ACTIVE, share=share)


def _publish(link: StreamOffer, *, status: str, share: int) -> None:
    link.status = link.published_status = status
    link.share = link.published_share = share


def _int(value: object, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return default
    return int(value)


# --- editing ----------------------------------------------------------------------------------


def next_seq(session: Session) -> int:
    """The next ``activated_seq``: larger than every value in use."""
    return (session.scalar(select(func.max(StreamOffer.activated_seq))) or 0) + 1


def get_stream(session: Session, stream_id: int) -> Stream:
    stream = session.get(Stream, stream_id)
    if stream is None:
        raise NotFoundError(f"Stream {stream_id} is not in the local database")
    return stream


def _offers_stream(session: Session, stream_id: int) -> Stream:
    stream = get_stream(session, stream_id)
    if not has_offers(stream):
        raise ConflictError(f"Stream {stream_id} is not a stream with offers")
    return stream


def _link(stream: Stream, offer_id: int) -> StreamOffer:
    for link in stream.links:
        if link.offer_id == offer_id:
            return link
    raise NotFoundError(f"Offer {offer_id} is not in stream {stream.id}")


def _rebalance(stream: Stream) -> None:
    """``rebalance`` over the stream's active links (``disabled`` ones in Keitaro count too)."""
    active = [link for link in stream.links if link.status == ACTIVE]
    shares = rebalance(
        Slot(key=link.offer_id, share=link.share, pinned=link.pinned, order=link.activated_seq)
        for link in active
    )
    for link in active:
        link.share = shares[link.offer_id]


def add_offer(
    session: Session,
    client: KeitaroClient | None,
    stream_id: int,
    offer_id: int,
    now: datetime,
) -> Stream:
    """Add: add an offer as active; a removed one is brought back instead."""
    stream = _offers_stream(session, stream_id)
    existing = next((link for link in stream.links if link.offer_id == offer_id), None)
    if existing is not None:
        if existing.status == ACTIVE:
            raise ConflictError(f"Offer {offer_id} is already active in stream {stream_id}")
        return _bring_back(session, stream, existing)
    if catalog.find_active(session, client, offer_id, now) is None:
        raise FieldError({"offer_id": f"Offer {offer_id} is not an active offer in Keitaro"})
    stream.links.append(
        StreamOffer(
            offer_id=offer_id,
            share=0,
            status=ACTIVE,
            pinned=False,
            kt_state=ACTIVE,
            published_status=None,
            published_share=None,
            activated_seq=next_seq(session),
        )
    )
    _rebalance(stream)
    session.flush()
    return stream


def remove_offer(session: Session, stream_id: int, offer_id: int) -> Stream:
    """Remove: the offer becomes removed with share 0 and no pin; the rest are rebalanced."""
    stream = get_stream(session, stream_id)
    link = _link(stream, offer_id)
    if link.status != ACTIVE:
        raise ConflictError(f"Offer {offer_id} is already removed from stream {stream_id}")
    link.status = REMOVED
    link.share = 0
    link.pinned = False
    _rebalance(stream)
    session.flush()
    return stream


def restore_offer(session: Session, stream_id: int, offer_id: int) -> Stream:
    """Bring back: a removed offer becomes active again; shares are rebalanced."""
    stream = get_stream(session, stream_id)
    link = _link(stream, offer_id)
    if link.status != REMOVED:
        raise ConflictError(f"Offer {offer_id} is not removed from stream {stream_id}")
    return _bring_back(session, stream, link)


def _bring_back(session: Session, stream: Stream, link: StreamOffer) -> Stream:
    link.status = ACTIVE
    link.activated_seq = next_seq(session)
    _rebalance(stream)
    session.flush()
    return stream


def pin_offer(session: Session, stream_id: int, offer_id: int, pinned: bool) -> Stream:
    """Pin: pin or unpin an active offer; shares and the dirty flag do not change."""
    stream = get_stream(session, stream_id)
    link = _link(stream, offer_id)
    if link.status != ACTIVE:
        raise ConflictError(f"Only active offers can be pinned; offer {offer_id} is removed")
    link.pinned = pinned
    session.flush()
    return stream


def push_stream(session: Session, client: KeitaroClient, stream_id: int) -> Stream:
    """Push to KT: replace the stream's offers in Keitaro with its active offers."""
    stream = _offers_stream(session, stream_id)
    if not is_dirty(stream):
        raise ConflictError("Nothing to push: the stream has no unpublished changes")
    active = [link for link in sorted_links(stream) if link.status == ACTIVE]
    if not active:
        raise ConflictError("Cannot push: the stream has no active offers")
    total = sum(link.share for link in active)
    if total != 100:
        raise ConflictError(f"Cannot push: the shares of active offers sum to {total}%, not 100%")
    client.update_stream(
        stream.id,
        {
            "offers": [
                {"offer_id": link.offer_id, "share": link.share, "state": link.kt_state}
                for link in active
            ]
        },
    )
    for link in stream.links:
        link.published_status = link.status
        link.published_share = link.share
    session.flush()
    return stream


def cancel_stream(session: Session, stream_id: int) -> Stream:
    """Cancel: drop links added since the last publication, restore the rest. Pins stay,
    except that a link going back to removed loses its pin (only active offers are pinned)."""
    stream = get_stream(session, stream_id)
    for link in list(stream.links):
        if link.published_status is None or link.published_share is None:
            stream.links.remove(link)
            continue
        link.status = link.published_status
        link.share = link.published_share
        if link.status == REMOVED:
            link.pinned = False
    session.flush()
    return stream
