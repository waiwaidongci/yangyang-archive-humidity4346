"""Downstream work claims for the desiccant exchange team.

The published grouping is frozen per lineage.  A late correction triggers a
whole-batch refit; the new version's components are aligned one-to-one with the
published labels so the number of specimens keeping their group is maximised
and a pure group-number swap is not a reclassification.

While the refit awaits review, work is claimed against the published grouping
exactly as before.  When the refit finishes, a specimen whose aligned group
changes -- or which becomes low-confidence -- is recorded as a candidate change:
completed specimens keep their result and are flagged for recheck, unfinished
ones are withdrawn.  Only once the new version is approved *and* eligible do the
withdrawn specimens become claimable again under the new grouping.
"""
from src.domain import alignment, workstate
from src.enums import ClaimState, VersionState, WorkState
from src.errors import Problem
from src.models import audit
from src.models import lineage as lmodel


# --- successful refits ----------------------------------------------------


def record_version(conn, run, dataset, report):
    """Store a successful run as the lineage's pending refit version."""
    lineage_id = dataset["lineage_id"]
    lmodel.lock_lineage(conn, lineage_id)
    # A refit of a snapshot that a newer snapshot has already overtaken -- a
    # late correction that was submitted while this run was queued -- must not
    # overwrite the newer grouping.  Keep it on the record, but do not stage it.
    stale = lmodel.newer_result_exists(conn, lineage_id, dataset["version"])
    published = lmodel.published_version(conn, lineage_id)
    specimen_rows = lmodel.specimens(conn, lineage_id)
    records = report["artifact"]["records"]
    component_count = len(report["diagnostics"]["components"])

    if published is not None:
        components = {row["id"]: row["component"] for row in records}
        mapping = alignment.align(
            {specimen["specimen_id"]: specimen["group_label"] for specimen in specimen_rows},
            components, component_count,
        )
    else:
        mapping = alignment.align({}, {}, component_count)

    assignments = [
        {
            "id": row["id"],
            "group": int(mapping[row["component"]]),
            "component": int(row["component"]),
            "probability": row["component_probability"],
            "low_confidence": bool(row["review"]),
        }
        for row in records
    ]
    groups = sorted(
        (
            {"group": int(mapping[c["component"]]), "component": int(c["component"]),
             "center": c["center"], "weight": c["weight"]}
            for c in report["diagnostics"]["components"]
        ),
        key=lambda group: group["group"],
    )
    state = VersionState.SUPERSEDED.value if stale else VersionState.PENDING.value
    version = lmodel.insert_version(
        conn, lineage_id, dataset, run["id"], state,
        report["metrics"], report["handoff"]["eligible"], mapping, groups, assignments,
    )
    if stale:
        return version
    # A newer refit replaces older *pending* versions; approved history stays.
    conn.execute(
        "UPDATE lineage_versions SET state='superseded', effective_at=clock_timestamp() "
        "WHERE lineage_id=%s AND state='pending' AND id<>%s AND ordinal<%s",
        (lineage_id, version["id"], version["ordinal"]),
    )
    _stage(conn, lineage_id, version)
    return version


def _stage(conn, lineage_id, version):
    """Record the overlay of a pending refit and withdraw affected work."""
    published = lmodel.published_version(conn, lineage_id)
    assignments = {row["id"]: row for row in version["assignments"]}

    if published is None:
        # Nothing is published yet, so no specimen has a frozen grouping and no
        # work can be claimed.  The newest refit simply (re)defines the board.
        lmodel.delete_specimens(conn, lineage_id)
        for specimen_id, row in assignments.items():
            lmodel.insert_specimen(
                conn, lineage_id, specimen_id, version["id"], int(row["group"]),
                bool(row["low_confidence"]),
            )
        lmodel.replace_candidates(conn, lineage_id, version["id"], [
            {"specimen_id": specimen_id, "candidate_group": int(row["group"]),
             "candidate_low_confidence": bool(row["low_confidence"]), "changed": False}
            for specimen_id, row in assignments.items()
        ])
        return

    board = lmodel.lock_specimens(conn, lineage_id)
    published_id = published["id"]
    # Baseline is the published grouping.  If this refit superseded an earlier
    # pending refit, specimens may have been withdrawn against that older
    # overlay; recompute from the published state.
    candidates = []
    for specimen_id, specimen in board.items():
        current = assignments.get(specimen_id)
        if current is None:
            continue
        candidate_group = int(current["group"])
        candidate_low = bool(current["low_confidence"])
        changed = workstate.reclassified(
            specimen["group_label"], specimen["low_confidence"], candidate_group, candidate_low)
        candidates.append({
            "specimen_id": specimen_id, "candidate_group": candidate_group,
            "candidate_low_confidence": candidate_low, "changed": changed,
        })
        if not changed:
            # No longer in doubt: release an earlier withdrawal, and drop a
            # provisional recheck that no approved version justified.
            fields = {}
            if specimen["state"] == WorkState.WITHDRAWN:
                fields["state"] = WorkState.AVAILABLE.value
            if specimen["recheck"] and specimen["recheck_version_id"] != published_id:
                fields["recheck"] = False
                fields["recheck_version_id"] = None
            if fields:
                lmodel.update_specimen(conn, lineage_id, specimen_id, **fields)
            continue
        if specimen["state"] == WorkState.COMPLETED:
            lmodel.update_specimen(
                conn, lineage_id, specimen_id, recheck=True, recheck_version_id=version["id"])
        elif specimen["state"] in (WorkState.AVAILABLE.value, WorkState.CLAIMED.value):
            if specimen["active_claim_id"] is not None:
                lmodel.withdraw_claim(conn, specimen["active_claim_id"], version["id"])
            lmodel.update_specimen(conn, lineage_id, specimen_id,
                                   state=WorkState.WITHDRAWN.value, active_claim_id=None)

    lmodel.replace_candidates(conn, lineage_id, version["id"], candidates)


def approve(conn, version_id, actor_id):
    located = lmodel.version(conn, version_id)
    if located is None:
        raise Problem(404, "version_missing", "Version was not found.")
    lineage_id = located["lineage_id"]
    lmodel.lock_lineage(conn, lineage_id)
    version = lmodel.version(conn, version_id, lock=True)
    if version["state"] != VersionState.PENDING:
        raise Problem(409, "version_finalized", "This version already has a final decision.")
    if not version["eligible"]:
        raise Problem(409, "gate_not_met", "The reported value did not meet the handoff rule.")

    lmodel.set_state(conn, version_id, VersionState.APPROVED.value, approved=True)
    candidates = lmodel.candidates(conn, lineage_id, version_id)
    board = lmodel.lock_specimens(conn, lineage_id)
    for specimen_id, specimen in board.items():
        candidate = candidates.get(specimen_id)
        if candidate is None:
            # A specimen that the newest snapshot dropped keeps its published
            # grouping; it simply stops being part of this lineage's board.
            continue
        fields = {
            "published_version_id": version_id,
            "group_label": candidate["candidate_group"],
            "low_confidence": candidate["candidate_low_confidence"],
        }
        if specimen["state"] == WorkState.WITHDRAWN.value:
            fields["state"] = WorkState.AVAILABLE.value
        elif specimen["state"] == WorkState.COMPLETED.value and candidate["changed"]:
            fields["recheck"] = True
            fields["recheck_version_id"] = version_id
        lmodel.update_specimen(conn, lineage_id, specimen_id, **fields)
    lmodel.clear_candidates(conn, lineage_id)
    audit.record(conn, actor_id, "version.approved", version_id,
                 {"lineage_id": str(lineage_id), "ordinal": version["ordinal"]})


def reject(conn, version_id, actor_id):
    located = lmodel.version(conn, version_id)
    if located is None:
        raise Problem(404, "version_missing", "Version was not found.")
    lineage_id = located["lineage_id"]
    lmodel.lock_lineage(conn, lineage_id)
    version = lmodel.version(conn, version_id, lock=True)
    if version["state"] != VersionState.PENDING:
        raise Problem(409, "version_finalized", "This version already has a final decision.")
    lmodel.set_state(conn, version_id, VersionState.REJECTED.value)
    later = lmodel.pending_versions(conn, lineage_id)
    if later:
        # A newer refit is still pending; re-stage it so the board reflects it.
        lmodel.clear_candidates(conn, lineage_id)
        _stage(conn, lineage_id, later[0])
    elif lmodel.published_version(conn, lineage_id) is None:
        # Nothing was ever published for this lineage: the board only exists
        # because of this refit, so remove it.
        lmodel.delete_specimens(conn, lineage_id)
        lmodel.clear_candidates(conn, lineage_id)
    else:
        # No refit remains: drop the overlay and restore the published board.
        board = lmodel.lock_specimens(conn, lineage_id)
        lmodel.clear_candidates(conn, lineage_id)
        for specimen in board.values():
            fields = {}
            if specimen["state"] == WorkState.WITHDRAWN.value:
                fields["state"] = WorkState.AVAILABLE.value
            if specimen["recheck_version_id"] == version_id:
                fields["recheck"] = False
                fields["recheck_version_id"] = None
            if fields:
                lmodel.update_specimen(conn, lineage_id, specimen["specimen_id"], **fields)
    audit.record(conn, actor_id, "version.rejected", version_id,
                 {"lineage_id": str(lineage_id), "ordinal": version["ordinal"]})


# --- claims ---------------------------------------------------------------


def claim(conn, lineage_id, specimen_id, handler_id):
    lmodel.lock_lineage(conn, lineage_id)
    specimen = lmodel.specimen(conn, lineage_id, specimen_id, lock=True)
    if specimen is None:
        raise Problem(404, "specimen_missing", "Specimen was not found in this lineage.")
    if specimen["state"] != WorkState.AVAILABLE:
        raise Problem(409, "specimen_unavailable",
                      f"Specimen is currently {specimen['state']}.")
    if specimen["low_confidence"]:
        raise Problem(409, "specimen_low_confidence",
                      "Low-confidence specimens are not claimable.")
    version = lmodel.version(conn, specimen["published_version_id"])
    if version is None or version["state"] != VersionState.APPROVED:
        raise Problem(409, "group_not_published", "The specimen's group is not published.")
    row = lmodel.insert_claim(conn, lineage_id, specimen_id, specimen["published_version_id"], handler_id)
    lmodel.update_specimen(conn, lineage_id, specimen_id,
                           state=WorkState.CLAIMED.value, active_claim_id=row["id"])
    audit.record(conn, handler_id, "work.claimed", row["id"],
                 {"lineage_id": str(lineage_id), "specimen_id": specimen_id})
    return row


def complete(conn, claim_id, handler_id, specimen_no, key):
    if key is not None:
        existing = lmodel.claim_by_key(conn, handler_id, key)
        if existing is not None:
            return existing, False
    located = lmodel.claim(conn, claim_id)
    if located is None or located["handler_id"] != handler_id:
        raise Problem(404, "claim_missing", "Claim was not found.")
    # Serialise against refits on the lineage root, then the claim.  A refit
    # that withdraws this claim sets its state to 'withdrawn'; whoever commits
    # first wins, and the loser sees the other's state.
    lmodel.lock_lineage(conn, located["lineage_id"])
    row = lmodel.claim(conn, claim_id, lock=True)
    if row is None or row["handler_id"] != handler_id:
        raise Problem(404, "claim_missing", "Claim was not found.")
    if row["state"] == ClaimState.COMPLETED:
        # A retry after the fact returns the original completion without
        # recording a second one.
        return row, False
    if row["state"] != ClaimState.ACTIVE:
        raise Problem(409, "claim_withdrawn",
                      "A refit withdrew this claim before it was completed.")
    completed = lmodel.complete_claim(conn, claim_id, specimen_no, key)
    if completed is None:
        raise Problem(409, "claim_conflict", "The claim changed while it was being completed.")
    lmodel.update_specimen(conn, row["lineage_id"], row["specimen_id"],
                           state=WorkState.COMPLETED.value, active_claim_id=None)
    audit.record(conn, handler_id, "work.completed", claim_id,
                 {"lineage_id": str(row["lineage_id"]), "specimen_no": specimen_no})
    return completed, True


# --- views ----------------------------------------------------------------


def board(conn, lineage_id, group=None, state=None, limit=50, offset=0):
    lineage = lmodel.root(conn, lineage_id)
    if lineage is None:
        raise Problem(404, "lineage_missing", "Observation batch was not found.")
    published = lmodel.published_version(conn, lineage_id)
    rows = lmodel.specimens(conn, lineage_id)
    elements = _board_view(conn, lineage_id, rows, published)
    if group is not None:
        elements = [row for row in elements if row["group"] == group]
    if state is not None:
        elements = [row for row in elements if row["state"] == state]
    groups = _group_view(published)
    return {
        "lineage_id": lineage_id,
        "published_version": _version_ref(published),
        "refit_pending": bool(lmodel.pending_versions(conn, lineage_id)),
        "groups": groups,
        "total": len(elements),
        "offset": offset,
        "items": elements[offset:offset + limit],
    }


def _version_ref(version):
    if version is None:
        return None
    return {"id": version["id"], "ordinal": version["ordinal"],
            "dataset_version": version["dataset_version"], "approved_at": version["approved_at"]}


def _group_view(version):
    if version is None:
        return []
    return version["groups"] or []


def _board_view(conn, lineage_id, rows, published):
    candidates = lmodel.candidates(conn, lineage_id)
    elements = []
    for row in rows:
        # A specimen whose group has never been published cannot be worked on,
        # so it is omitted from the board until the first version is approved.
        if row["published_version_id"] is None:
            continue
        candidate = candidates.get(row["specimen_id"])
        item = {
            "specimen_id": row["specimen_id"],
            "group": row["group_label"],
            "low_confidence": row["low_confidence"],
            "state": row["state"],
            "recheck": row["recheck"],
        }
        if candidate is not None and candidate["changed"]:
            item["pending_group"] = candidate["candidate_group"]
            item["pending_low_confidence"] = candidate["candidate_low_confidence"]
        elements.append(item)
    return elements


def version_history(conn, lineage_id):
    lineage = lmodel.root(conn, lineage_id)
    if lineage is None:
        raise Problem(404, "lineage_missing", "Observation batch was not found.")
    versions = lmodel.versions(conn, lineage_id)
    return {
        "lineage_id": lineage_id,
        "items": [
            {
                "id": version["id"], "ordinal": version["ordinal"],
                "dataset_id": version["dataset_id"], "dataset_version": version["dataset_version"],
                "run_id": version["run_id"], "state": version["state"],
                "eligible": version["eligible"], "metrics": version["metrics"],
                "group_map": version["group_map"], "groups": version["groups"],
                "approved_at": version["approved_at"], "created_at": version["created_at"],
            }
            for version in versions
        ],
    }


def lineage_of_dataset(dataset):
    return dataset["lineage_id"]
