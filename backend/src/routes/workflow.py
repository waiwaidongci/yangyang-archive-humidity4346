from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from src.enums import Role
from src.principal import current_user, require
from src.schemas.workflow import (
    Board, ClaimItem, ClaimInput, CompletionInput, VersionHistory,
)
from src.services import claims as claim_service


router = APIRouter(prefix="/lineages/{lineage_id}", tags=["Work board"])


@router.get("", response_model=Board)
def board(
    lineage_id: UUID,
    group: Annotated[int | None, Query(ge=0, le=32)] = None,
    state: Annotated[str | None, Query(pattern="^(available|claimed|completed|withdrawn)$")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return claim_service.board(lineage_id, group, state, limit, offset)


@router.get("/versions", response_model=VersionHistory)
def versions(lineage_id: UUID, _user=Depends(current_user)):
    return claim_service.versions(lineage_id)


@router.post("/claims", response_model=ClaimItem, status_code=201)
def claim(
    lineage_id: UUID,
    data: ClaimInput,
    user=Depends(require(Role.HANDLER)),
):
    return claim_service.claim(lineage_id, data.specimen_id, user["id"])


@router.get("/claims", response_model=list[ClaimItem])
def list_claims(
    lineage_id: UUID,
    user=Depends(require(Role.HANDLER)),
):
    return claim_service.list_claims(user["id"], lineage_id)


@router.post("/claims/{claim_id}/complete", response_model=ClaimItem)
def complete(
    lineage_id: UUID,
    claim_id: UUID,
    data: CompletionInput,
    key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=96)] = None,
    user=Depends(require(Role.HANDLER)),
):
    # Retrying with the same Idempotency-Key returns the original completion
    # without recording a second one.
    return claim_service.complete(lineage_id, claim_id, data.specimen_no, user["id"], key)
