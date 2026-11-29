"""Transaction wrappers for the downstream work board and claims."""
from src.database import pool
from src.models import lineage as lmodel
from src.services import workflow


def board(lineage_id, group, state, limit, offset):
    with pool.connection() as conn:
        return workflow.board(conn, lineage_id, group, state, limit, offset)


def versions(lineage_id):
    with pool.connection() as conn:
        return workflow.version_history(conn, lineage_id)


def claim(lineage_id, specimen_id, handler_id):
    with pool.connection() as conn:
        return _claim_item(workflow.claim(conn, lineage_id, specimen_id, handler_id),
                           _handler(conn, handler_id))


def list_claims(handler_id, lineage_id):
    with pool.connection() as conn:
        rows = lmodel.claims_for_handler(conn, handler_id, lineage_id)
        return [_claim_item(row, _handler(conn, handler_id)) for row in rows]


def complete(lineage_id, claim_id, specimen_no, handler_id, key):
    with pool.connection() as conn:
        row, _created = workflow.complete(conn, claim_id, handler_id, specimen_no, key)
        return _claim_item(row, _handler(conn, handler_id))


def _handler(conn, handler_id):
    row = conn.execute("SELECT username FROM users WHERE id=%s", (handler_id,)).fetchone()
    return row["username"] if row else str(handler_id)


def _claim_item(row, handler):
    return {
        "id": row["id"],
        "lineage_id": row["lineage_id"],
        "specimen_id": row["specimen_id"],
        "version_id": row["version_id"],
        "handler": handler,
        "state": row["state"],
        "specimen_no": row["specimen_no"],
        "claimed_at": row["claimed_at"],
        "completed_at": row["completed_at"],
        "withdrawn_at": row["withdrawn_at"],
    }
