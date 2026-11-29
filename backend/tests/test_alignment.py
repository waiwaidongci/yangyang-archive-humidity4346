"""Unit tests for group-label alignment between two refits.

Run with ``python -m pytest`` (no database required).
"""
from src.domain.alignment import align


def _kept(published, components, mapping):
    return sum(1 for sid, label in published.items() if mapping[components[sid]] == label)


def test_first_version_uses_component_ids():
    assert align({}, {"a": 2}, 3) == {0: 0, 1: 1, 2: 2}


def test_full_swap_is_not_a_reclassification():
    published = {f"s{i}": i % 2 for i in range(20)}
    components = {sid: 1 - label for sid, label in published.items()}  # swapped
    mapping = align(published, components, 2)
    assert _kept(published, components, mapping) == 20


def test_maximises_specimens_keeping_their_group():
    published = {f"s{i}": (0 if i < 10 else 1) for i in range(20)}
    components = dict(published)
    components["s0"] = 1
    components["s1"] = 1
    mapping = align(published, components, 2)
    assert _kept(published, components, mapping) == 18


def test_new_component_gets_a_fresh_label():
    published = {f"s{i}": 0 for i in range(10)}
    components = {f"s{i}": (0 if i < 6 else 2) for i in range(10)}
    mapping = align(published, components, 3)
    assert sorted(mapping.values()) == [0, 1, 2]
    assert mapping[0] == 0


def test_mapping_is_a_bijection():
    published = {f"s{i}": (i % 2) for i in range(8)}
    components = {sid: 1 - label for sid, label in published.items()}
    mapping = align(published, components, 2)
    assert sorted(mapping.values()) == [0, 1]
