"""Rule 20: share rebalancing (AC5)."""

from adrobot.shares import Slot, rebalance


def free(key: int, order: int, share: int = 0) -> Slot:
    return Slot(key=key, share=share, pinned=False, order=order)


def pinned(key: int, share: int, order: int = 0) -> Slot:
    return Slot(key=key, share=share, pinned=True, order=order)


def test_rule20_three_offers_split_34_33_33_last_added_gets_the_remainder() -> None:
    result = rebalance([free(1, order=1), free(2, order=2), free(3, order=3)])
    assert result == {3: 34, 1: 33, 2: 33}


def test_rule20_four_offers_split_25_each() -> None:
    result = rebalance([free(k, order=k) for k in (1, 2, 3, 4)])
    assert result == {1: 25, 2: 25, 3: 25, 4: 25}


def test_rule20_pinned_25_and_two_free_split_38_37_25() -> None:
    result = rebalance([pinned(1, 25, order=1), free(2, order=2), free(3, order=3)])
    assert result == {1: 25, 3: 38, 2: 37}


def test_rule20_remainder_goes_to_the_most_recently_activated_first() -> None:
    # 100 / 7 = 14 rest 2: the two most recently added or restored offers get 15,
    # whatever their position in the input.
    orders = {1: 3, 2: 9, 3: 1, 4: 2, 5: 8, 6: 4, 7: 5}
    result = rebalance([free(key, order=order) for key, order in orders.items()])
    assert result == {2: 15, 5: 15, 1: 14, 3: 14, 4: 14, 6: 14, 7: 14}
    assert sum(result.values()) == 100


def test_rule20_pinned_sum_at_least_100_leaves_zero_for_free_offers() -> None:
    result = rebalance([pinned(1, 60), pinned(2, 50), free(3, order=1), free(4, order=2)])
    assert result == {1: 60, 2: 50, 3: 0, 4: 0}
    result = rebalance([pinned(1, 100), free(2, order=1)])
    assert result == {1: 100, 2: 0}


def test_rule20_all_pinned_keep_their_shares() -> None:
    result = rebalance([pinned(1, 30), pinned(2, 30)])
    assert result == {1: 30, 2: 30}


def test_rule20_single_offer_gets_100() -> None:
    assert rebalance([free(7, order=1, share=40)]) == {7: 100}


def test_rule20_zero_active_offers_gives_nothing() -> None:
    assert rebalance([]) == {}
