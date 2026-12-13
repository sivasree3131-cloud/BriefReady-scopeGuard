from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator


class BriefAnalyzeRequest(BaseModel):
    raw_brief: str = Field(min_length=20, max_length=50000)
    title: str | None = None
    domain: str | None = None
    budget: str | None = None
    timeline: str | None = None
    preset_id: str | None = None
    review_id: str | None = None  # set when re-analysing an existing review (keeps snapshots attached)


class Requirement(BaseModel):
    id: str
    text: str
    evidence: str
    category: str
    requirement_type: Literal["feature", "screen", "constraint"]
    priority: Literal["high", "medium", "low"]
    confidence: int = Field(ge=0, le=100)


class RiskItem(BaseModel):
    id: str
    category: str
    title: str
    description: str
    severity: Literal["high", "medium", "low"]
    score: int = Field(ge=0, le=100)
    evidence: str | None = None
    evidence_status: Literal["verified", "absence"]
    mitigation: str


class Clarification(BaseModel):
    id: str
    question: str
    reason: str
    category: str
    evidence: str | None = None


class Deliverable(BaseModel):
    id: str
    name: str
    evidence: str | None = None
    status: Literal["verified", "needs-definition"]


class Dependency(BaseModel):
    id: str
    name: str
    reason: str
    evidence: str | None = None


class BriefSection(BaseModel):
    id: str
    index: int
    title: str
    description: str
    content: str
    evidence: list[str] = Field(default_factory=list)


class BriefMetrics(BaseModel):
    requirements_count: int
    feature_count: int
    screen_count: int
    constraint_count: int
    verified_evidence_count: int
    clarification_count: int
    high_risk_count: int
    medium_risk_count: int


class BriefAnalysis(BaseModel):
    id: str
    title: str
    domain: str
    raw_brief: str
    created_at: datetime
    requirements: list[Requirement]
    risks: list[RiskItem]
    clarifications: list[Clarification]
    deliverables: list[Deliverable]
    dependencies: list[Dependency]
    sections: list[BriefSection]
    metrics: BriefMetrics
    feasibility_score: int = Field(ge=0, le=100)
    risk_score: int = Field(ge=0, le=100)
    approval_status: Literal["ready", "conditional", "blocked"]
    blockers: list[str]
    budget_summary: str
    timeline_summary: str
    budget_present: bool
    timeline_present: bool
    budget_verified: bool = False    # budget text appears in the client's own words
    timeline_verified: bool = False  # timeline text appears in the client's own words
    content_hash: str = ""           # fingerprint of the analysed content (used by signoffs)
    risk_score_basis: str = ""       # plain-language explanation of how risk_score was calculated


class SnapshotCreate(BaseModel):
    label: str = Field(min_length=1, max_length=80)

    @field_validator("label")
    @classmethod
    def _strip_label(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Snapshot label cannot be empty")
        return value


class Snapshot(BaseModel):
    id: str
    analysis_id: str
    label: str
    created_at: datetime
    analysis: BriefAnalysis


class SnapshotSummary(BaseModel):
    id: str
    label: str
    created_at: datetime


class DiffItem(BaseModel):
    key: str
    label: str
    change_type: Literal["added", "removed", "modified"]
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    summary: str = ""


class ScalarChange(BaseModel):
    key: str
    label: str
    before: str
    after: str
    changed: bool


class SnapshotDiff(BaseModel):
    from_snapshot: SnapshotSummary
    to_snapshot: SnapshotSummary
    requirements: list[DiffItem]
    blockers: list[DiffItem]
    risks: list[DiffItem]
    clarifications: list[DiffItem]
    scalars: list[ScalarChange] = Field(default_factory=list)
    added_count: int
    removed_count: int
    modified_count: int
    unchanged_count: int
    identical: bool = False


class SignoffCreate(BaseModel):
    reviewer_name: str = Field(min_length=1, max_length=80)
    decision: Literal["approved", "rejected", "needs_changes"]
    notes: str = Field(default="", max_length=2000)
    snapshot_id: str | None = None

    @field_validator("reviewer_name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Reviewer name is required")
        return value


class Signoff(BaseModel):
    id: str
    analysis_id: str
    snapshot_id: str | None = None
    reviewer_name: str
    decision: Literal["approved", "rejected", "needs_changes"]
    notes: str
    created_at: datetime
    analysis_hash: str = ""  # which version of the analysis this decision was made on
