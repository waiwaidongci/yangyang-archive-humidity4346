"""Pure state helpers for the specimen board between two refits."""


def reclassified(published_group, published_low, candidate_group, candidate_low):
    """True when a refit truly changes a specimen's published handling.

    A different group is a reclassification.  A group-number swap alone is not
    (alignment has already mapped it back to the published label).  Turning
    low-confidence is a change even when the group stays the same.
    """
    if candidate_group != published_group:
        return True
    return bool(candidate_low) and not bool(published_low)
