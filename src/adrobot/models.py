"""Database tables.

IDs of campaigns, streams and offers are Keitaro's own IDs. A ``StreamOffer`` row is our copy of
one offer inside a stream: its current (edited) state, the state last published to Keitaro, and
what the share rebalancer needs (spec 001 rules 14-23).
"""

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

ACTIVE = "active"
REMOVED = "removed"
DISABLED = "disabled"


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s_%(column_1_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


class Campaign(Base):
    __tablename__ = "campaigns"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String)
    alias: Mapped[str] = mapped_column(String)

    streams: Mapped[list["Stream"]] = relationship(
        back_populates="campaign",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="(Stream.position, Stream.id)",
    )


class Stream(Base):
    """A Keitaro stream (flow). Only ``schema == "landings"`` streams carry offer links."""

    __tablename__ = "streams"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String)
    type: Mapped[str] = mapped_column(String)
    position: Mapped[int] = mapped_column(Integer)
    schema: Mapped[str] = mapped_column(String)

    campaign: Mapped[Campaign] = relationship(back_populates="streams")
    links: Mapped[list["StreamOffer"]] = relationship(
        back_populates="stream", cascade="all, delete-orphan", passive_deletes=True
    )


class Offer(Base):
    """Cache of the Keitaro offer catalog (``GET /offers``).

    ``fetched_at`` (naive UTC) is when the row was last seen in the catalog; the newest value is
    the time of the last refresh. Rows that drop out of the catalog stay (streams may still link
    to them) with ``state = "missing"``; offers linked from a stream but never seen in the
    catalog get the name ``Offer #<id>``, ``state = "missing"`` and no ``fetched_at``.
    """

    __tablename__ = "offers"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String)
    state: Mapped[str] = mapped_column(String)
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime)


class StreamOffer(Base):
    """One offer in one stream.

    - ``status``/``share``: the current state, ``active`` or ``removed`` (removed rows have share
      0 and stay as the archive with a Bring back button).
    - ``published_status``/``published_share``: the state last published to (or fetched from)
      Keitaro; ``NULL`` means the link was added after the last publication.
    - ``kt_state``: the link state in Keitaro (``active``/``disabled``), sent back unchanged.
    - ``activated_seq``: grows on every add or bring back; the largest value is the offer
      activated last, which gets the rounding remainder first (rule 20).
    """

    __tablename__ = "stream_offers"
    __table_args__ = (
        UniqueConstraint("stream_id", "offer_id"),
        CheckConstraint("status IN ('active', 'removed')", name="status"),
        CheckConstraint(
            "published_status IS NULL OR published_status IN ('active', 'removed')",
            name="published_status",
        ),
        CheckConstraint("kt_state IN ('active', 'disabled')", name="kt_state"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    stream_id: Mapped[int] = mapped_column(ForeignKey("streams.id", ondelete="CASCADE"))
    offer_id: Mapped[int] = mapped_column(ForeignKey("offers.id"))
    share: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(8))
    pinned: Mapped[bool] = mapped_column(default=False)
    kt_state: Mapped[str] = mapped_column(String(8))
    published_status: Mapped[str | None] = mapped_column(String(8))
    published_share: Mapped[int | None] = mapped_column(Integer)
    activated_seq: Mapped[int] = mapped_column(Integer)

    stream: Mapped[Stream] = relationship(back_populates="links")
    offer: Mapped[Offer] = relationship(lazy="joined")
