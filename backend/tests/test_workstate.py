"""Unit tests for the specimen reclassification rule."""
from src.domain.workstate import reclassified


def test_same_group_and_confidence_is_unchanged():
    assert not reclassified(0, False, 0, False)


def test_different_group_is_a_reclassification():
    assert reclassified(0, False, 1, False)


def test_becoming_low_confidence_is_a_reclassification():
    assert reclassified(0, False, 0, True)


def test_staying_low_confidence_in_same_group_is_unchanged():
    assert not reclassified(0, True, 0, True)


def test_clearing_low_confidence_is_unchanged_group():
    # Regaining confidence does not move the specimen to a new group.
    assert not reclassified(0, True, 0, False)
