"""Persistence for lineages, refit versions, corrections, specimens and claims."""
from uuid import uuid4

from psycopg.types.json import Jsonb


VERSION_FIELDS = (
    "id, lineage_id, dataset_id, run_id, ordinal, dataset_version, state, metrics, "
    "eligible, group_map, groups, assignments, effective_at, approved_at, created_at"
)

SPECIMEN_FIELDS = (
    "lineage_id, specimen_id, published_version_id, group_label, low_confidence, state, "
    "recheck, recheck_version_id, active_claim_id, updated_at"
)

CANDIDATE_FIELDS = (
    "lineage_id, specimen_id, version_id, candidate_group, candidate_low_confidence, changed"
)

CLAIM_FIELDS = (
    "id, lineage_id, specimen_id, version_id, handler_id, state, specimen_no, "
    "completion_key, claimed_at, completed_at, withdrawn_at, withdrawn_by_version, effective_at"
)


# --- datasets / lineages --------------------------------------------------


def root(conn, lineage_id, lock=False):
    statement = "SELECT * FROM datasets WHERE id=%s"
    if lock:
        statement += " FOR UPDATE"
    return conn.execute(statement, (lineage_id,)).fetchone()


def lock_lineage(conn, lineage_id):
    """Serialise every mutation for a lineage on its root row.

    Refits, approvals, rejections, claims and completions all touch the same
    specimen board, so taking this one row first gives them a single, shared
    lock order and removes deadlock risk.
    """
    return conn.execute(
        "SELECT * FROM datasets WHERE id=%s FOR UPDATE", (lineage_id,)
    ).fetchone()


def newer_result_exists(conn, lineage_id, dataset_version):
    return conn.execute(
        "SELECT 1 FROM lineage_versions WHERE lineage_id=%s AND dataset_version>%s "
        "AND state IN ('pending','approved') LIMIT 1",
        (lineage_id, dataset_version),
    ).fetchone() is not None


def latest_dataset(conn, lineage_id):
    return conn.execute(
        "SELECT * FROM datasets WHERE lineage_id=%s ORDER BY version DESC LIMIT 1",
        (lineage_id,),
    ).fetchone()


def dataset_versions(conn, lineage_id):
    return conn.execute(
        "SELECT id, name, checksum, row_count, version, lineage_id, created_at "
        "FROM datasets WHERE lineage_id=%s ORDER BY version",
        (lineage_id,),
    ).fetchall()


def latest_run_parameters(conn, lineage_id):
    row = conn.execute(
        """SELECT r.parameters FROM runs r JOIN datasets d ON d.id=r.dataset_id
        WHERE d.lineage_id=%s AND r.state='succeeded' ORDER BY r.finished_at DESC LIMIT 1""",
        (lineage_id,),
    ).fetchone()
    return row["parameters"] if row else None


def delete_specimens(conn, lineage_id):
    conn.execute("DELETE FROM specimen_candidates WHERE lineage_id=%s", (lineage_id,))
    conn.execute("DELETE FROM specimens WHERE lineage_id=%s", (lineage_id,))


# --- versions -------------------------------------------------------------


def version(conn, version_id, lock=False):
    statement = f"SELECT {VERSION_FIELDS} FROM lineage_versions WHERE id=%s"
    if lock:
        statement += " FOR UPDATE"
    return conn.execute(statement, (version_id,)).fetchone()


def version_by_run(conn, run_id):
    return conn.execute(
        f"SELECT {VERSION_FIELDS} FROM lineage_versions WHERE run_id=%s", (run_id,)
    ).fetchone()


def versions(conn, lineage_id):
    return conn.execute(
        f"SELECT {VERSION_FIELDS} FROM lineage_versions WHERE lineage_id=%s ORDER BY ordinal",
        (lineage_id,),
    ).fetchall()


def published_version(conn, lineage_id, lock=False):
    statement = (
        f"SELECT {VERSION_FIELDS} FROM lineage_versions "
        "WHERE lineage_id=%s AND state='approved' ORDER BY ordinal DESC LIMIT 1"
    )
    if lock:
        statement += " FOR UPDATE"
    return conn.execute(statement, (lineage_id,)).fetchone()


def latest_version(conn, lineage_id):
    return conn.execute(
        f"SELECT {VERSION_FIELDS} FROM lineage_versions "
        "WHERE lineage_id=%s ORDER BY ordinal DESC LIMIT 1",
        (lineage_id,),
    ).fetchone()


def pending_versions(conn, lineage_id):
    return conn.execute(
        f"SELECT {VERSION_FIELDS} FROM lineage_versions "
        "WHERE lineage_id=%s AND state='pending' ORDER BY dataset_version DESC, ordinal DESC",
        (lineage_id,),
    ).fetchall()


def insert_version(conn, lineage_id, dataset, run_id, state, metrics, eligible,
                   group_map, groups, assignments):
    ordinal = conn.execute(
        "SELECT COALESCE(max(ordinal),0)+1 AS n FROM lineage_versions WHERE lineage_id=%s",
        (lineage_id,),
    ).fetchone()["n"]
    return conn.execute(
        f"""INSERT INTO lineage_versions(
            id, lineage_id, dataset_id, run_id, ordinal, dataset_version, state,
            metrics, eligible, group_map, groups, assignments)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING {VERSION_FIELDS}""",
        (
            uuid4(), lineage_id, dataset["id"], run_id, ordinal, dataset["version"], state,
            Jsonb(metrics) if metrics is not None else None, eligible,
            Jsonb(group_map) if group_map is not None else None,
            Jsonb(groups) if groups is not None else None, Jsonb(assignments),
        ),
    ).fetchone()


def set_state(conn, version_id, state, approved=False):
    if approved:
        return conn.execute(
            "UPDATE lineage_versions SET state=%s, approved_at=clock_timestamp(), "
            "effective_at=clock_timestamp() WHERE id=%s AND state='pending' RETURNING id",
            (state, version_id),
        ).fetchone()
    return conn.execute(
        "UPDATE lineage_versions SET state=%s, effective_at=clock_timestamp() "
        "WHERE id=%s AND state='pending' RETURNING id",
        (state, version_id),
    ).fetchone()


def supersede_pending_below(conn, lineage_id, dataset_version):
    return conn.execute(
        "UPDATE lineage_versions SET state='superseded', effective_at=clock_timestamp() "
        "WHERE lineage_id=%s AND state='pending' AND dataset_version<%s RETURNING id",
        (lineage_id, dataset_version),
    ).fetchall()


# --- specimens ------------------------------------------------------------


def lock_specimens(conn, lineage_id):
    rows = conn.execute(
        f"SELECT {SPECIMEN_FIELDS} FROM specimens WHERE lineage_id=%s "
        "ORDER BY specimen_id FOR UPDATE",
        (lineage_id,),
    ).fetchall()
    return {row["specimen_id"]: row for row in rows}


def specimens(conn, lineage_id):
    return conn.execute(
        f"SELECT {SPECIMEN_FIELDS} FROM specimens WHERE lineage_id=%s ORDER BY specimen_id",
        (lineage_id,),
    ).fetchall()


def specimen(conn, lineage_id, specimen_id, lock=False):
    statement = f"SELECT {SPECIMEN_FIELDS} FROM specimens WHERE lineage_id=%s AND specimen_id=%s"
    if lock:
        statement += " FOR UPDATE"
    return conn.execute(statement, (lineage_id, specimen_id)).fetchone()


def insert_specimen(conn, lineage_id, specimen_id, version_id, group_label, low_confidence,
                    state="available"):
    conn.execute(
        """INSERT INTO specimens(
            lineage_id, specimen_id, published_version_id, group_label, low_confidence, state)
        VALUES (%s,%s,%s,%s,%s,%s)""",
        (lineage_id, specimen_id, version_id, group_label, low_confidence, state),
    )


def update_specimen(conn, lineage_id, specimen_id, **fields):
    assignments = ", ".join(f"{name}=%s" for name in fields)
    conn.execute(
        f"UPDATE specimens SET {assignments}, updated_at=clock_timestamp() "
        "WHERE lineage_id=%s AND specimen_id=%s",
        (*fields.values(), lineage_id, specimen_id),
    )


# --- pending refit overlay ------------------------------------------------


def candidates(conn, lineage_id, version_id=None):
    if version_id is None:
        rows = conn.execute(
            f"SELECT {CANDIDATE_FIELDS} FROM specimen_candidates WHERE lineage_id=%s",
            (lineage_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            f"SELECT {CANDIDATE_FIELDS} FROM specimen_candidates "
            "WHERE lineage_id=%s AND version_id=%s",
            (lineage_id, version_id),
        ).fetchall()
    return {row["specimen_id"]: row for row in rows}


def replace_candidates(conn, lineage_id, version_id, rows):
    conn.execute("DELETE FROM specimen_candidates WHERE lineage_id=%s", (lineage_id,))
    for row in rows:
        conn.execute(
            """INSERT INTO specimen_candidates(
                lineage_id, specimen_id, version_id, candidate_group,
                candidate_low_confidence, changed)
            VALUES (%s,%s,%s,%s,%s,%s)""",
            (lineage_id, row["specimen_id"], version_id, row["candidate_group"],
             row["candidate_low_confidence"], row["changed"]),
        )


def clear_candidates(conn, lineage_id):
    conn.execute("DELETE FROM specimen_candidates WHERE lineage_id=%s", (lineage_id,))


# --- claims ---------------------------------------------------------------


def insert_claim(conn, lineage_id, specimen_id, version_id, handler_id):
    return conn.execute(
        f"""INSERT INTO work_claims(id, lineage_id, specimen_id, version_id, handler_id)
        VALUES (%s,%s,%s,%s,%s) RETURNING {CLAIM_FIELDS}""",
        (uuid4(), lineage_id, specimen_id, version_id, handler_id),
    ).fetchone()


def claim(conn, claim_id, lock=False):
    statement = f"SELECT {CLAIM_FIELDS} FROM work_claims WHERE id=%s"
    if lock:
        statement += " FOR UPDATE"
    return conn.execute(statement, (claim_id,)).fetchone()


def claim_by_key(conn, handler_id, key):
    if key is None:
        return None
    return conn.execute(
        f"SELECT {CLAIM_FIELDS} FROM work_claims WHERE handler_id=%s AND completion_key=%s",
        (handler_id, key),
    ).fetchone()


def active_claim(conn, lineage_id, specimen_id):
    return conn.execute(
        f"SELECT {CLAIM_FIELDS} FROM work_claims WHERE lineage_id=%s AND specimen_id=%s "
        "AND state='active'",
        (lineage_id, specimen_id),
    ).fetchone()


def claims_for_handler(conn, handler_id, lineage_id=None):
    if lineage_id is None:
        return conn.execute(
            f"SELECT {CLAIM_FIELDS} FROM work_claims WHERE handler_id=%s "
            "ORDER BY claimed_at DESC, id DESC", (handler_id,),
        ).fetchall()
    return conn.execute(
        f"SELECT {CLAIM_FIELDS} FROM work_claims WHERE handler_id=%s AND lineage_id=%s "
        "ORDER BY claimed_at DESC, id DESC", (handler_id, lineage_id),
    ).fetchall()


def complete_claim(conn, claim_id, specimen_no, key):
    return conn.execute(
        """UPDATE work_claims SET state='completed', specimen_no=%s, completion_key=%s,
        completed_at=clock_timestamp(), effective_at=clock_timestamp()
        WHERE id=%s AND state='active' RETURNING """ + CLAIM_FIELDS,
        (specimen_no, key, claim_id),
    ).fetchone()


def withdraw_claim(conn, claim_id, version_id):
    return conn.execute(
        """UPDATE work_claims SET state='withdrawn', withdrawn_at=clock_timestamp(),
        effective_at=clock_timestamp(), withdrawn_by_version=%s
        WHERE id=%s AND state='active' RETURNING id""",
        (version_id, claim_id),
    ).fetchone()


# --- corrections ----------------------------------------------------------


def insert_correction(conn, lineage_id, dataset_id, row_id, values, note, actor_id,
                      refit_dataset_id):
    correction_id = uuid4()
    conn.execute(
        """INSERT INTO corrections(
            id, lineage_id, dataset_id, row_id, values, note, created_by, refit_dataset_id)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
        (correction_id, lineage_id, dataset_id, row_id, Jsonb(values), note, actor_id,
         refit_dataset_id),
    )
    return correction_id


def corrections(conn, lineage_id):
    return conn.execute(
        "SELECT id, lineage_id, dataset_id, row_id, values, note, refit_dataset_id, created_at "
        "FROM corrections WHERE lineage_id=%s ORDER BY created_at DESC, id",
        (lineage_id,),
    ).fetchall()
