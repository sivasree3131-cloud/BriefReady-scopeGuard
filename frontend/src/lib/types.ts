export type Severity = "high" | "medium" | "low";
export type SignoffDecision = "approved" | "rejected" | "needs_changes";

export interface BriefAnalyzeRequest {
  raw_brief: string; title?: string; domain?: string; budget?: string; timeline?: string; preset_id?: string; review_id?: string;
}
export interface Requirement { id: string; text: string; evidence: string; category: string; requirement_type: "feature" | "screen" | "constraint"; priority: Severity; confidence: number }
export interface RiskItem { id: string; category: string; title: string; description: string; severity: Severity; score: number; evidence: string | null; evidence_status: "verified" | "absence"; mitigation: string }
export interface Clarification { id: string; question: string; reason: string; category: string; evidence: string | null }
export interface Deliverable { id: string; name: string; evidence: string | null; status: "verified" | "needs-definition" }
export interface Dependency { id: string; name: string; reason: string; evidence: string | null }
export interface BriefSection { id: string; index: number; title: string; description: string; content: string; evidence: string[] }
export interface BriefMetrics { requirements_count: number; feature_count: number; screen_count: number; constraint_count: number; verified_evidence_count: number; clarification_count: number; high_risk_count: number; medium_risk_count: number }

export interface BriefAnalysis {
  id: string; title: string; domain: string; raw_brief: string; created_at: string;
  requirements: Requirement[]; risks: RiskItem[]; clarifications: Clarification[]; deliverables: Deliverable[]; dependencies: Dependency[]; sections: BriefSection[];
  metrics: BriefMetrics; feasibility_score: number; risk_score: number; approval_status: "ready" | "conditional" | "blocked"; blockers: string[];
  budget_summary: string; timeline_summary: string; budget_present: boolean; timeline_present: boolean;
  budget_verified: boolean; timeline_verified: boolean; content_hash: string; risk_score_basis: string;
}

export interface Snapshot { id: string; analysis_id: string; label: string; created_at: string; analysis: BriefAnalysis }
export interface SnapshotSummary { id: string; label: string; created_at: string }
export interface DiffItem { key: string; label: string; change_type: "added" | "removed" | "modified"; before: Record<string, unknown> | null; after: Record<string, unknown> | null; summary: string }
export interface ScalarChange { key: string; label: string; before: string; after: string; changed: boolean }
export interface SnapshotDiff {
  from_snapshot: SnapshotSummary; to_snapshot: SnapshotSummary;
  requirements: DiffItem[]; blockers: DiffItem[]; risks: DiffItem[]; clarifications: DiffItem[]; scalars: ScalarChange[];
  added_count: number; removed_count: number; modified_count: number; unchanged_count: number; identical: boolean;
}
export interface SignoffCreate { reviewer_name: string; decision: SignoffDecision; notes: string; snapshot_id: string | null }
export interface Signoff { id: string; analysis_id: string; snapshot_id: string | null; reviewer_name: string; decision: SignoffDecision; notes: string; created_at: string; analysis_hash: string }
