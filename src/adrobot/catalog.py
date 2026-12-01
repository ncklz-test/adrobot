"""The offer catalog cache (spec 001 rule 6c).

``GET /offers`` returns the whole catalog, so it is cached in the ``offers`` table and fetched
again at most once per ``REFRESH_INTERVAL``, or when an offer we need is not in the cache.
A refresh is committed at once, so a failing operation does not throw the fresh catalog away;
callers refresh before they change anything else. Times are naive UTC.
"""

from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from adrobot.keitaro import KeitaroClient, KeitaroNotConfiguredError
from adrobot.models import ACTIVE, Offer

REFRESH_INTERVAL = timedelta(seconds=60)
SEARCH_LIMIT = 20
MISSING = "missing"

Clock = Callable[[], datetime]


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def refresh(session: Session, client: KeitaroClient | None, now: datetime) -> None:
    """Replace the cached catalog with ``GET /offers``; rows that left it become ``missing``."""
    if client is None:
        raise KeitaroNotConfiguredError
    items = client.list_offers()
    cached = {offer.id: offer for offer in session.scalars(select(Offer))}
    listed: set[int] = set()
    for item in items:
        offer_id = item.get("id")
        if not isinstance(offer_id, int) or offer_id in listed:
            continue
        listed.add(offer_id)
        offer = cached.get(offer_id)
        if offer is None:
            offer = Offer(id=offer_id)
            session.add(offer)
        offer.name = str(item.get("name") or f"Offer #{offer_id}")
        offer.state = str(item.get("state") or ACTIVE)
        offer.fetched_at = now
    for offer_id, offer in cached.items():
        if offer_id not in listed:
            offer.state = MISSING
    session.commit()


def refresh_if_stale(session: Session, client: KeitaroClient | None, now: datetime) -> None:
    last = session.scalar(select(func.max(Offer.fetched_at)))
    if last is None or now - last >= REFRESH_INTERVAL:
        refresh(session, client, now)


def search(
    session: Session, client: KeitaroClient | None, query: str, now: datetime
) -> list[Offer]:
    """Up to ``SEARCH_LIMIT`` active offers: the one whose ID equals ``query`` first, then those
    whose name contains it (case-insensitive). An empty query lists the first offers by ID."""
    refresh_if_stale(session, client, now)
    offers = session.scalars(select(Offer).where(Offer.state == ACTIVE).order_by(Offer.id)).all()
    query = query.strip()
    needle = query.casefold()
    exact = [offer for offer in offers if str(offer.id) == query]
    named = [offer for offer in offers if offer not in exact and needle in offer.name.casefold()]
    return (exact + named)[:SEARCH_LIMIT]


def find_active(
    session: Session, client: KeitaroClient | None, offer_id: int, now: datetime
) -> Offer | None:
    """The active offer ``offer_id``, fetching the catalog again if the cache does not have it."""
    offer = session.get(Offer, offer_id)
    if offer is None or offer.state != ACTIVE:
        refresh(session, client, now)
        offer = session.get(Offer, offer_id)
    return offer if offer is not None and offer.state == ACTIVE else None


def ensure_known(
    session: Session, client: KeitaroClient | None, offer_ids: Iterable[int], now: datetime
) -> None:
    """Give every ID an ``offers`` row (for its name), fetching the catalog once if some lack one.

    Offers the catalog does not list get a placeholder named ``Offer #<id>``.
    """
    wanted = set(offer_ids)
    known = set(session.scalars(select(Offer.id).where(Offer.id.in_(wanted))))
    if wanted <= known:
        return
    refresh(session, client, now)
    known = set(session.scalars(select(Offer.id).where(Offer.id.in_(wanted))))
    for offer_id in sorted(wanted - known):
        session.add(Offer(id=offer_id, name=f"Offer #{offer_id}", state=MISSING, fetched_at=None))
    session.flush()
