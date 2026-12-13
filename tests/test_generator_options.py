"""Проверки генератора экземпляров для управляемых серий опытов."""

import pytest

from group_discount_optimization.generator import make_instance


def test_make_instance_applies_fixed_group_parameters():
    instance = make_instance(
        18,
        10,
        2,
        1234,
        thresholds=[5, 6],
        discount_range=(20, 20),
        bonus_range=(10, 10),
    )

    assert instance.n == 18
    assert instance.target_item_count == 10
    assert instance.group_count == 2
    assert [group.min_selected_for_discount for group in instance.groups] == [5, 6]
    assert all(group.weight_discount_percent == 20 for group in instance.groups)
    assert all(group.utility_bonus_percent == 10 for group in instance.groups)
    assert all(group.min_selected_for_discount <= group.item_count for group in instance.groups)
    assert instance.ungrouped_item_count >= 1


def test_make_instance_is_reproducible_for_equal_seed():
    first = make_instance(18, 10, 2, 777, thresholds=[4, 4])
    second = make_instance(18, 10, 2, 777, thresholds=[4, 4])

    assert first.capacity == second.capacity
    assert [(item.weight, item.utility) for item in first.items] == [
        (item.weight, item.utility) for item in second.items
    ]
    assert [group.item_ids for group in first.groups] == [group.item_ids for group in second.groups]


def test_make_instance_rejects_threshold_count_mismatch():
    with pytest.raises(ValueError):
        make_instance(18, 10, 2, 1, thresholds=[4, 4, 4])
