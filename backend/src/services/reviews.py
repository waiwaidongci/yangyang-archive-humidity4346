from src.database import pool
from src.enums import RunState, Verdict
from src.errors import Problem
from src.models import audit, reviews, runs
from src.models import lineage as lmodel
from src.services import workflow


def read(run_id):
    with pool.connection() as conn:
        review = reviews.retrieve(conn, run_id)
    if review is None:
        raise Problem(404, "review_missing", "The run has no final review.")
    return review


def decide(run_id, actor_id, data):
    with pool.connection() as conn:
        run = runs.retrieve(conn, run_id, lock=True)
        if run is None:
            raise Problem(404, "run_missing", "Run was not found.")
        existing = reviews.retrieve(conn, run_id)
        if existing is not None:
            if existing["verdict"] == data.verdict and existing["note"] == data.note:
                return existing
            raise Problem(409, "review_finalized", "This run already has a final review.")
        if run["state"] != RunState.SUCCEEDED:
            raise Problem(409, "run_not_complete", "Review requires a successful run.")
        if data.verdict == Verdict.APPROVE and not run["report"]["handoff"]["eligible"]:
            raise Problem(409, "gate_not_met", "The reported value did not meet the handoff rule.")
        review = reviews.create(conn, run_id, actor_id, data)
        # The review is the version decision: approving a run publishes its
        # grouping, rejecting it restores the previously published board.
        version = lmodel.version_by_run(conn, run_id)
        if version is not None and version["state"] == "pending":
            if data.verdict == Verdict.APPROVE:
                workflow.approve(conn, version["id"], actor_id)
            else:
                workflow.reject(conn, version["id"], actor_id)
        audit.record(conn, actor_id, "review.finalized", run_id, {"verdict": data.verdict.value})
        return review
