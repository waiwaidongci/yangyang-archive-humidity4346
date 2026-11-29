import hashlib
import json
from uuid import uuid4

from psycopg.types.json import Jsonb

from src.cache import wake_worker
from src.database import pool
from src.domain.contract import MIN_ROWS, Observation, normalize
from src.errors import Problem
from src.models import audit, datasets, lineage as lmodel


def prepare(data):
    try:
        rows = normalize([row.model_dump() for row in data.rows])
    except ValueError as error:
        raise Problem(422, "invalid_observations", str(error)) from None
    if len(rows) < MIN_ROWS:
        raise Problem(422, "insufficient_rows", f"This project requires at least {MIN_ROWS} observations.")
    checksum = hashlib.sha256(
        json.dumps(rows, sort_keys=True, separators=(",", ":"), allow_nan=False).encode(),
    ).hexdigest()
    return rows, checksum


def ingest(data, actor_id):
    rows, checksum = prepare(data)
    with pool.connection() as conn:
        item, created = datasets.insert(conn, data.name, checksum, rows, actor_id)
        if item["checksum"] != checksum:
            raise Problem(409, "dataset_name_conflict", "That name already identifies different observations.")
        if created:
            audit.record(conn, actor_id, "dataset.ingested", item["id"], {"rows": len(rows), "checksum": checksum})
    return item


def detail(dataset_id):
    with pool.connection() as conn:
        record = datasets.retrieve(conn, dataset_id)
    if record is None:
        raise Problem(404, "dataset_missing", "Observation batch was not found.")
    return {**record, "preview": record["rows"][:5]}


def list_batches(limit, offset):
    with pool.connection() as conn:
        return datasets.latest(conn, limit, offset)


def correct(dataset_id, corrections, actor_id):
    """Apply late corrections to a batch, then enqueue a whole-batch refit.

    The whole batch is refitted (never a single row), and a new dataset version
    is appended to the same lineage so the published grouping and the refit
    share one identity.
    """
    with pool.connection() as conn:
        root = lmodel.root(conn, dataset_id)
        if root is None:
            raise Problem(404, "dataset_missing", "Observation batch was not found.")
        lineage_id = root["lineage_id"]
        lmodel.lock_lineage(conn, lineage_id)
        # Corrections always base on the newest snapshot of the lineage.
        base = lmodel.latest_dataset(conn, lineage_id)
        rows = {row["id"]: row for row in base["rows"]}
        changed = False
        for correction in corrections:
            if correction.id not in rows:
                raise Problem(422, "unknown_specimen",
                              f"Correction targets an unknown specimen: {correction.id}.")
            merged = {**rows[correction.id], **correction.values()}
            updated = Observation.model_validate(merged).model_dump()
            if updated != rows[correction.id]:
                changed = True
            rows[correction.id] = updated
        if not changed:
            # Every correction matches the current snapshot; nothing to refit.
            latest = lmodel.latest_version(conn, lineage_id)
            return {
                "dataset": base,
                "run": {"id": latest["run_id"]} if latest else None,
                "created": False,
            }
        normalized = normalize([rows[row["id"]] for row in base["rows"]])
        checksum = hashlib.sha256(
            json.dumps(normalized, sort_keys=True, separators=(",", ":"), allow_nan=False).encode(),
        ).hexdigest()
        # Name the snapshot after the lineage's base name and its new version.
        lineage_name = lmodel.root(conn, lineage_id)["name"]
        version_number = base["version"] + 1
        name = f"{lineage_name}.v{version_number}"
        version_row, created = datasets.append_version(
            conn, lineage_id, name, checksum, normalized, actor_id,
        )
        if created:
            for correction in corrections:
                lmodel.insert_correction(
                    conn, lineage_id, version_row["id"], correction.id,
                    correction.values(), correction.note, actor_id, version_row["id"],
                )
            parameters = Jsonb(lmodel.latest_run_parameters(conn, lineage_id) or {"components": 2})
            run = conn.execute(
                """INSERT INTO runs(id,dataset_id,parameters,created_by)
                VALUES (%s,%s,%s,%s) RETURNING id, dataset_id, parameters, state, attempts,
                    created_at, finished_at, failure""",
                (uuid4(), version_row["id"], parameters, actor_id),
            ).fetchone()
            audit.record(conn, actor_id, "dataset.correction", version_row["id"],
                         {"lineage_id": str(lineage_id), "rows": len(normalized),
                          "corrections": len(corrections), "run_id": str(run["id"])})
    if created:
        wake_worker()
    return {"dataset": version_row, "run": run, "created": created}

