from typing import Annotated

from fastapi import APIRouter, Depends, Query

from src.cache import client
from src.database import pool
from src.domain import contract, decision
from src.enums import Role
from src.models import audit
from src.principal import require


router = APIRouter(tags=["Operations"])


@router.get("/healthz")
def health():
    with pool.connection() as conn:
        conn.execute("SELECT 1").fetchone()
    client.ping()
    return {"status": "healthy", "project": contract.SLUG, "postgres": "ready", "redis": "ready"}


@router.get("/api/workflow")
def workflow():
    return {
        "project": contract.SLUG, "title": contract.TITLE, "method": contract.METHOD,
        "team": contract.TEAM, "workflow": contract.WORKFLOW, "downstream": contract.DOWNSTREAM,
        "resource": f"/api/{contract.RESOURCE}", "sample_file": contract.SAMPLE_FILE,
        "observation": contract.Observation.model_json_schema(),
        "parameters": contract.Parameters.model_json_schema(),
        "handoff_rule": decision.RULE,
        "work_board": {
            "board": "/api/lineages/{lineage_id}",
            "versions": "/api/lineages/{lineage_id}/versions",
            "claims": "/api/lineages/{lineage_id}/claims",
            "complete": "/api/lineages/{lineage_id}/claims/{claim_id}/complete",
            "corrections": f"/api/{contract.RESOURCE}/{{dataset_id}}/corrections",
            "roles": {"board": "any", "claim/complete": "handler", "corrections": "analyst"},
            "rules": [
                "Claim work only from an approved published grouping.",
                "A late correction refits the whole batch and appends a dataset version.",
                "Aligned labels maximise specimens keeping their published group; a label swap is not a reclassification.",
                "When a refit finishes, changed completed specimens keep their result and are flagged for recheck; changed unfinished ones are withdrawn.",
                "Withdrawn specimens become claimable only after the refit is approved and eligible.",
                "Completions and withdrawals take effect in the order they commit; a retried completion does not double-count.",
            ],
        },
    }


@router.get("/api/audit")
def recent_audit(
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    _user=Depends(require(Role.REVIEWER)),
):
    with pool.connection() as conn:
        return audit.recent(conn, limit)
