"""Share rebalancing after Add, Remove and Bring back, as a pure function."""

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class Slot:
    """One active offer of a stream as the rebalancer sees it.

    ``order`` grows each time an offer is added or brought back, so the largest value is the
    offer activated last.
    """

    key: int
    share: int
    pinned: bool
    order: int


def rebalance(slots: Iterable[Slot]) -> dict[int, int]:
    """Return the new integer share of every active offer, keyed by ``Slot.key``.

    Pinned offers keep their share. ``max(0, 100 - pinned total)`` is split evenly between the
    unpinned ones, and the remainder goes out 1% at a time, most recently activated first.
    """
    slots = list(slots)
    result = {slot.key: slot.share for slot in slots if slot.pinned}
    free = sorted((slot for slot in slots if not slot.pinned), key=lambda s: s.order, reverse=True)
    if not free:
        return result
    rest = max(0, 100 - sum(result.values()))
    base, remainder = divmod(rest, len(free))
    for index, slot in enumerate(free):
        result[slot.key] = base + (1 if index < remainder else 0)
    return result
