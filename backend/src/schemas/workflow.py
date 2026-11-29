from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CorrectionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    rise_delta: float | None = Field(default=None, ge=0, le=35)
    decay_hours: float | None = Field(default=None, ge=0, le=100)
    temp_c: float | None = Field(default=None, ge=5, le=40)
    note: str = Field(min_length=4, max_length=600)

    def values(self) -> dict[str, Any]:
        return self.model_dump(exclude={"id", "note"}, exclude_none=True)


class CorrectionBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    corrections: list[CorrectionInput] = Field(min_length=1, max_length=500)

    def validate_targets(self) -> None:
        seen = set()
        for correction in self.corrections:
            if correction.id in seen:
                raise ValueError(f"Duplicate correction for specimen {correction.id}.")
            seen.add(correction.id)
            if not correction.values():
                raise ValueError(f"Correction for {correction.id} has no new observation values.")


class CorrectionResult(BaseModel):
    dataset_id: UUID
    dataset_version: int
    run_id: UUID | None
    created: bool


class ClaimInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    specimen_id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")


class CompletionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    specimen_no: str = Field(min_length=1, max_length=120)


class ClaimItem(BaseModel):
    id: UUID
    lineage_id: UUID
    specimen_id: str
    version_id: UUID
    handler: str
    state: str
    specimen_no: str | None
    claimed_at: datetime
    completed_at: datetime | None
    withdrawn_at: datetime | None


class BoardItem(BaseModel):
    specimen_id: str
    group: int
    low_confidence: bool
    state: str
    recheck: bool
    pending_group: int | None = None
    pending_low_confidence: bool | None = None


class VersionRef(BaseModel):
    id: UUID
    ordinal: int
    dataset_version: int
    approved_at: datetime | None


class GroupCenter(BaseModel):
    group: int
    component: int
    center: dict[str, float]
    weight: float


class Board(BaseModel):
    lineage_id: UUID
    published_version: VersionRef | None
    refit_pending: bool
    groups: list[GroupCenter]
    total: int
    offset: int
    items: list[BoardItem]


class VersionItem(BaseModel):
    id: UUID
    ordinal: int
    dataset_id: UUID
    dataset_version: int
    run_id: UUID
    state: str
    eligible: bool
    metrics: dict[str, Any] | None
    group_map: dict[str, int] | None
    groups: list[GroupCenter] | None
    approved_at: datetime | None
    created_at: datetime


class VersionHistory(BaseModel):
    lineage_id: UUID
    items: list[VersionItem]
