import json
import logging

from src.database import pool
from src.domain import algorithm, decision
from src.domain.contract import Parameters
from src.models import audit, datasets, runs
from src.services import workflow


logger = logging.getLogger(__name__)


def process_one():
    with pool.connection() as conn:
        job = runs.claim(conn)
        if job is None:
            return False
        dataset = datasets.retrieve(conn, job["dataset_id"])
    report = None
    failure = None
    try:
        parameters = Parameters.model_validate(job["parameters"])
        result = algorithm.evaluate(dataset["rows"], parameters)
        records = result["records"]
        if not records or any(set(record) != set(records[0]) for record in records):
            raise ValueError("Calculation returned inconsistent output rows.")
        report = {
            "dataset_sha256": dataset["checksum"],
            "observations": dataset["row_count"],
            "metrics": result["metrics"],
            "diagnostics": result["diagnostics"],
            "handoff": decision.handoff(result),
            "artifact": {"columns": list(records[0]), "records": records},
        }
        json.dumps(report, allow_nan=False)
    except ValueError as error:
        failure = str(error)[:300]
        report = None
    except Exception:
        logger.exception("Run %s failed", job["id"])
        failure = "Calculation failed. Review the runtime log and submit a new run."
        report = None

    try:
        with pool.connection() as conn:
            saved = runs.finish(conn, job["id"], job["claim_token"], report, failure)
            if saved and report is not None:
                # Record the refit as a lineage version and stage its effect on
                # the work board in the same transaction as the run outcome.
                fresh = datasets.retrieve(conn, job["dataset_id"])
                workflow.record_version(conn, job, fresh, report)
            if saved:
                audit.record(conn, job["created_by"], "run.failed" if failure else "run.succeeded",
                             job["id"], {"attempt": job["attempts"]})
    except Exception:
        logger.exception("Run %s could not record its lineage version", job["id"])
        # The transaction rolled back, so the run is still 'running' under this
        # claim.  Close it as failed instead of letting the lease expire.
        with pool.connection() as conn:
            runs.finish(conn, job["id"], job["claim_token"], None,
                        "The lineage version could not be recorded. Retry the batch.")
    return True
