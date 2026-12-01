"""The offer catalog cache and the offer search over it.

``GET /offers`` returns the whole catalog, so it is cached in the ``offers`` table and fetched
again at most once per ``REFRESH_INTERVAL``, or when an offer we need is not in the cache.
A refresh is committed at once, so a failing operation does not throw the fresh catalog away;
callers refresh before they change anything else. Times are naive UTC.

Requests run in a thread pool, so refreshes are serialised by ``_refresh_lock``: a request that
waited for it checks the cache again and reuses the catalog another request has just fetched.
After a failed ``GET /offers`` the same error is returned for ``FAILURE_BACKOFF`` without calling
Keitaro again, so requests queued behind a timeout do not each wait for their own timeout.
"""

import threading
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from adrobot.keitaro import KeitaroClient, KeitaroError, KeitaroNotConfiguredError
from adrobot.models import ACTIVE, Offer

REFRESH_INTERVAL = timedelta(seconds=60)
FAILURE_BACKOFF = timedelta(seconds=10)
SEARCH_LIMIT = 20
MISSING = "missing"

Clock = Callable[[], datetime]

_refresh_lock = threading.Lock()
# When the last refresh failed and how; read and written only under _refresh_lock.
_last_failure: tuple[datetime, KeitaroError] | None = None


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def refresh(session: Session, client: KeitaroClient | None, now: datetime) -> None:
    """Replace the cached catalog with ``GET /offers``; rows that left it become ``missing``.

    Call it holding ``_refresh_lock``.
    """
    global _last_failure
    if client is None:
        raise KeitaroNotConfiguredError
    if _last_failure is not None and now - _last_failure[0] < FAILURE_BACKOFF:
        failed = _last_failure[1]
        raise KeitaroError(failed.status, failed.message)
    try:
        items = client.list_offers()
    except KeitaroError as error:
        _last_failure = (now, error)
        raise
    _last_failure = None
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
    with _refresh_lock:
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
        with _refresh_lock:
            offer = session.get(Offer, offer_id, populate_existing=True)
            if offer is None or offer.state != ACTIVE:
                refresh(session, client, now)
                offer = session.get(Offer, offer_id)
    return offer if offer is not None and offer.state == ACTIVE else None


def ensure_known(
    session: Session, client: KeitaroClient | None, offer_ids: Iterable[int], now: datetime
) -> None:
    """Give every ID an ``offers`` row (for its name), fetching the catalog once if some lack one.

    Offers the catalog does not list get a placeholder named ``Offer #<id>``, committed with the
    refresh so that a request waiting for the lock finds them.
    """
    wanted = set(offer_ids)
    known = set(session.scalars(select(Offer.id).where(Offer.id.in_(wanted))))
    if wanted <= known:
        return
    with _refresh_lock:
        known = set(session.scalars(select(Offer.id).where(Offer.id.in_(wanted))))
        if wanted <= known:
            return
        refresh(session, client, now)
        known = set(session.scalars(select(Offer.id).where(Offer.id.in_(wanted))))
        for offer_id in sorted(wanted - known):
            session.add(
                Offer(id=offer_id, name=f"Offer #{offer_id}", state=MISSING, fetched_at=None)
            )
        session.commit()
