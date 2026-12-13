import io
import re
import textwrap
import uuid
from datetime import datetime, timezone
from difflib import SequenceMatcher

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import PlainTextResponse, StreamingResponse
from pymongo.errors import PyMongoError
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from lib.analyzer import DEFERRED_RE, analyze_brief, content_hash, risk_score_calc
from lib.db import db
from models.brief import (
    BriefAnalysis, BriefAnalyzeRequest, DiffItem, ScalarChange, Signoff, SignoffCreate, Snapshot, SnapshotCreate, SnapshotDiff, SnapshotSummary,
)

router = APIRouter(prefix="/briefs", tags=["briefs"])


def _db_error(exc: Exception) -> HTTPException:
    return HTTPException(status_code=503, detail="Database is unavailable. Please try again.")


@router.post("/analyze", response_model=BriefAnalysis)
async def create_analysis(payload: BriefAnalyzeRequest):
    try:
        if payload.review_id:
            if not await db.brief_analyses.find_one({"id": payload.review_id}):
                raise HTTPException(status_code=404, detail="Review not found")
        analysis = analyze_brief(payload.raw_brief, payload.title, payload.domain, payload.budget, payload.timeline, payload.review_id)
        if payload.review_id:  # re-analysis: same review id, so its snapshots and signoffs stay attached
            await db.brief_analyses.replace_one({"id": payload.review_id}, analysis.model_dump())
        else:
            await db.brief_analyses.insert_one(analysis.model_dump())
    except PyMongoError as exc:
        raise _db_error(exc)
    return analysis


@router.get("/history", response_model=list[BriefAnalysis])
async def get_history():
    try:
        docs = await db.brief_analyses.find().sort("created_at", -1).to_list(50)
    except PyMongoError as exc:
        raise _db_error(exc)
    return [BriefAnalysis(**doc) for doc in docs]


@router.get("/{analysis_id}", response_model=BriefAnalysis)
async def get_analysis(analysis_id: str):
    try:
        doc = await db.brief_analyses.find_one({"id": analysis_id})
    except PyMongoError as exc:
        raise _db_error(exc)
    if not doc:
        raise HTTPException(status_code=404, detail="Analysis not found")
    return BriefAnalysis(**doc)


async def _target(analysis_id: str, snapshot_id: str | None) -> BriefAnalysis:
    """The analysis an action applies to: a saved snapshot's frozen copy, or the current review."""
    await get_analysis(analysis_id)
    if not snapshot_id:
        return await get_analysis(analysis_id)
    snap = await db.brief_snapshots.find_one({"id": snapshot_id, "analysis_id": analysis_id})
    if not snap:
        raise HTTPException(status_code=404, detail="Snapshot not found for this analysis")
    return BriefAnalysis(**snap["analysis"])


def _hash(a: BriefAnalysis) -> str:
    return a.content_hash or content_hash(a)


@router.post("/{analysis_id}/snapshots", response_model=Snapshot)
async def create_snapshot(analysis_id: str, payload: SnapshotCreate):
    analysis = await get_analysis(analysis_id)
    try:
        existing = await db.brief_snapshots.find({"analysis_id": analysis_id}).to_list(200)
        if any(str(doc.get("label", "")).strip().lower() == payload.label.lower() for doc in existing):
            raise HTTPException(status_code=409, detail="A snapshot with this label already exists for this review. Use a new label.")
        same = next((doc for doc in existing if (doc.get("analysis") or {}).get("content_hash") and doc["analysis"]["content_hash"] == _hash(analysis)), None)
        if same:
            raise HTTPException(status_code=409, detail=f"Nothing has changed since the snapshot \"{same['label']}\". Change the brief and re-analyze before saving another snapshot.")
        snapshot = Snapshot(id=f"snapshot_{uuid.uuid4().hex[:10]}", analysis_id=analysis_id, label=payload.label, created_at=datetime.now(timezone.utc), analysis=analysis)
        await db.brief_snapshots.insert_one(snapshot.model_dump())
    except PyMongoError as exc:
        raise _db_error(exc)
    return snapshot


@router.get("/{analysis_id}/snapshots", response_model=list[Snapshot])
async def get_snapshots(analysis_id: str):
    await get_analysis(analysis_id)
    try:
        docs = await db.brief_snapshots.find({"analysis_id": analysis_id}).sort("created_at", -1).to_list(200)
    except PyMongoError as exc:
        raise _db_error(exc)
    return [Snapshot(**doc) for doc in docs]


def _diff_key(value: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", "", value.lower())).strip()


def _plain(item: dict) -> dict:
    return {k: v for k, v in item.items() if k != "id"}


def _changed_fields(old: dict, new: dict) -> str:
    parts = []
    for field in sorted(set(old) | set(new)):
        if field == "id" or old.get(field) == new.get(field):
            continue
        ov, nv = old.get(field), new.get(field)
        if isinstance(ov, (str, int, float, type(None))) and isinstance(nv, (str, int, float, type(None))) and len(str(ov)) < 90 and len(str(nv)) < 90:
            parts.append(f"{field.replace('_', ' ')}: {ov} → {nv}")
        else:
            parts.append(f"{field.replace('_', ' ')} changed")
    return "; ".join(parts)


def _diff_items(before: list[dict], after: list[dict], key_field: str, label_field: str) -> tuple[list[DiffItem], int, int, int, int]:
    before_map = {_diff_key(str(i.get(key_field, ""))): i for i in before}
    after_map = {_diff_key(str(i.get(key_field, ""))): i for i in after}
    changes: list[DiffItem] = []
    unchanged = 0
    removed_keys = sorted(set(before_map) - set(after_map))
    added_keys = sorted(set(after_map) - set(before_map))
    # an item whose wording changed shows up as removed + added; pair the closest ones as "modified"
    # global best-first pairing (not first-come), so one removed item can't steal a better match
    candidates = sorted(((SequenceMatcher(None, rk, ak).ratio(), rk, ak) for rk in removed_keys for ak in added_keys), reverse=True)
    pairs: list[tuple[str, str]] = []
    used_r: set[str] = set()
    used_a: set[str] = set()
    for ratio, rk, ak in candidates:
        if ratio < 0.6:
            break
        if rk in used_r or ak in used_a:
            continue
        pairs.append((rk, ak))
        used_r.add(rk)
        used_a.add(ak)
    free_added = [ak for ak in added_keys if ak not in used_a]
    paired_removed = used_r
    for key in sorted(set(before_map) & set(after_map)):
        old, new = before_map[key], after_map[key]
        if _plain(old) != _plain(new):
            changes.append(DiffItem(key=key, label=str(new.get(label_field, key)), change_type="modified", before=old, after=new, summary=_changed_fields(old, new)))
        else:
            unchanged += 1
    for rk, ak in pairs:
        old, new = before_map[rk], after_map[ak]
        changes.append(DiffItem(key=ak, label=str(new.get(label_field, ak)), change_type="modified", before=old, after=new, summary="Wording changed" + (f"; {_changed_fields(old, new)}" if _changed_fields(old, new) else "")))
    for rk in removed_keys:
        if rk not in paired_removed:
            changes.append(DiffItem(key=rk, label=str(before_map[rk].get(label_field, rk)), change_type="removed", before=before_map[rk]))
    for ak in free_added:
        changes.append(DiffItem(key=ak, label=str(after_map[ak].get(label_field, ak)), change_type="added", after=after_map[ak]))
    added = sum(1 for c in changes if c.change_type == "added")
    removed = sum(1 for c in changes if c.change_type == "removed")
    modified = sum(1 for c in changes if c.change_type == "modified")
    order = {"added": 0, "modified": 1, "removed": 2}
    changes.sort(key=lambda c: (order[c.change_type], c.label))
    return changes, added, removed, modified, unchanged


@router.get("/{analysis_id}/snapshots/compare", response_model=SnapshotDiff)
async def compare_snapshots(analysis_id: str, from_snapshot_id: str = Query(min_length=1), to_snapshot_id: str = Query(min_length=1)):
    if from_snapshot_id == to_snapshot_id:
        raise HTTPException(status_code=400, detail="Choose two different snapshots to compare")
    await get_analysis(analysis_id)
    try:
        docs = await db.brief_snapshots.find({"id": {"$in": [from_snapshot_id, to_snapshot_id]}, "analysis_id": analysis_id}).to_list(2)
    except PyMongoError as exc:
        raise _db_error(exc)
    by_id = {doc["id"]: doc for doc in docs}
    if from_snapshot_id not in by_id or to_snapshot_id not in by_id:
        raise HTTPException(status_code=404, detail="Both snapshots must belong to this analysis")
    before = BriefAnalysis(**by_id[from_snapshot_id]["analysis"])
    after = BriefAnalysis(**by_id[to_snapshot_id]["analysis"])
    requirements, a1, r1, m1, u1 = _diff_items([i.model_dump() for i in before.requirements], [i.model_dump() for i in after.requirements], "text", "text")
    risks, a2, r2, m2, u2 = _diff_items([i.model_dump() for i in before.risks], [i.model_dump() for i in after.risks], "title", "title")
    clarifications, a3, r3, m3, u3 = _diff_items([i.model_dump() for i in before.clarifications], [i.model_dump() for i in after.clarifications], "question", "question")
    blockers, a4, r4, m4, u4 = _diff_items([{"value": v} for v in before.blockers], [{"value": v} for v in after.blockers], "value", "value")
    scalar_defs = [
        ("risk_score", "Risk score", f"{before.risk_score}/100", f"{after.risk_score}/100"),
        ("feasibility_score", "Feasibility score", f"{before.feasibility_score}/100", f"{after.feasibility_score}/100"),
        ("approval_status", "Approval readiness", before.approval_status, after.approval_status),
        ("budget", "Budget signal", before.budget_summary, after.budget_summary),
        ("timeline", "Timeline signal", before.timeline_summary, after.timeline_summary),
        ("requirements_count", "Requirements", str(before.metrics.requirements_count), str(after.metrics.requirements_count)),
    ]
    scalars = [ScalarChange(key=k, label=l, before=b, after=a, changed=b != a) for k, l, b, a in scalar_defs]
    added, removed, modified, unchanged = a1 + a2 + a3 + a4, r1 + r2 + r3 + r4, m1 + m2 + m3 + m4, u1 + u2 + u3 + u4
    return SnapshotDiff(
        from_snapshot=SnapshotSummary(id=from_snapshot_id, label=by_id[from_snapshot_id]["label"], created_at=by_id[from_snapshot_id]["created_at"]),
        to_snapshot=SnapshotSummary(id=to_snapshot_id, label=by_id[to_snapshot_id]["label"], created_at=by_id[to_snapshot_id]["created_at"]),
        requirements=requirements, blockers=blockers, risks=risks, clarifications=clarifications, scalars=scalars,
        added_count=added, removed_count=removed, modified_count=modified, unchanged_count=unchanged,
        identical=(added + removed + modified == 0 and not any(s.changed for s in scalars)),
    )


@router.post("/{analysis_id}/snapshots/{snapshot_id}/restore", response_model=BriefAnalysis)
async def restore_snapshot(analysis_id: str, snapshot_id: str):
    await get_analysis(analysis_id)
    snapshot = await db.brief_snapshots.find_one({"id": snapshot_id, "analysis_id": analysis_id})
    if not snapshot:
        raise HTTPException(status_code=404, detail="Snapshot not found")
    analysis = BriefAnalysis(**snapshot["analysis"])
    try:
        await db.brief_analyses.replace_one({"id": analysis_id}, analysis.model_dump())  # snapshots stay untouched
    except PyMongoError as exc:
        raise _db_error(exc)
    return analysis


@router.get("/{analysis_id}/audit/risk-score")
async def audit_risk_score(analysis_id: str, snapshot_id: str | None = None):
    """Recompute the risk score from the stored risks and compare it with the stored value."""
    a = await _target(analysis_id, snapshot_id)
    scores = [r.score for r in a.risks]
    calc = risk_score_calc(scores)
    expected_severity = lambda s: "high" if s >= 70 else "medium" if s >= 40 else "low"
    return {
        "stored_score": a.risk_score, "recomputed_score": calc["score"], "matches": a.risk_score == calc["score"],
        "formula": "round(0.6 x max + 0.4 x average)", "calculation": calc,
        "risks": [{"title": r.title, "score": r.score, "severity": r.severity, "severity_matches_rule": r.severity == expected_severity(r.score)} for r in a.risks],
    }


@router.post("/{analysis_id}/signoffs", response_model=Signoff)
async def create_signoff(analysis_id: str, payload: SignoffCreate):
    target = await _target(analysis_id, payload.snapshot_id)
    if payload.decision == "approved" and target.blockers and not payload.notes.strip():
        raise HTTPException(status_code=422, detail=f"This version has {len(target.blockers)} unresolved approval blocker(s). Add notes explaining why you are approving anyway.")
    signoff = Signoff(id=f"signoff_{uuid.uuid4().hex[:10]}", analysis_id=analysis_id, snapshot_id=payload.snapshot_id, reviewer_name=payload.reviewer_name, decision=payload.decision, notes=payload.notes.strip(), created_at=datetime.now(timezone.utc), analysis_hash=_hash(target))
    try:
        await db.brief_signoffs.insert_one(signoff.model_dump())  # append-only: decisions are never edited or overwritten
    except PyMongoError as exc:
        raise _db_error(exc)
    return signoff


@router.get("/{analysis_id}/signoffs", response_model=list[Signoff])
async def get_signoffs(analysis_id: str):
    await get_analysis(analysis_id)
    try:
        docs = await db.brief_signoffs.find({"analysis_id": analysis_id}).sort("created_at", -1).to_list(200)
    except PyMongoError as exc:
        raise _db_error(exc)
    return [Signoff(**doc) for doc in docs]


# ------------------------------------------------------------------ exports
def _markdown(a: BriefAnalysis) -> str:
    lines = [f"# {a.title}", "", f"**Domain:** {a.domain}  ", f"**Approval readiness (analysis):** {a.approval_status.upper()}  ", f"**Feasibility:** {a.feasibility_score}/100  ", f"**Risk:** {a.risk_score}/100  ", f"**How the risk score is calculated:** {a.risk_score_basis}", "", "## Source brief", a.raw_brief, "", "## Review signals", f"- Requirements: {a.metrics.requirements_count} ({a.metrics.feature_count} features, {a.metrics.screen_count} screens, {a.metrics.constraint_count} constraints)", f"- Verified evidence: {a.metrics.verified_evidence_count}", f"- High risks: {a.metrics.high_risk_count}", f"- Budget: {a.budget_summary}", f"- Timeline: {a.timeline_summary}", "", "## Approval blockers"]
    lines += [f"- {b}" for b in a.blockers] or ["- None detected"]
    lines += ["", "## Requirements"]
    for item in a.requirements:
        lines += [f"### {item.text}", f"- Category: {item.category} · Type: {item.requirement_type} · Priority: {item.priority}", f"> Evidence: {item.evidence}", ""]
    lines += ["## Risk matrix"]
    for item in a.risks:
        lines += [f"### {item.title} · {item.severity.upper()} ({item.score}/100)", item.description, f"- Mitigation: {item.mitigation}", f"- Evidence: {item.evidence or 'Not stated by client'}", ""]
    lines += ["## Clarifications"]
    for item in a.clarifications:
        lines += [f"- **{item.question}** — {item.reason}", ""]
    lines += ["## Ten-section brief"]
    for section in a.sections:
        lines += [f"### {section.title}", section.content]
        lines += [f"> {e}" for e in section.evidence]
        lines.append("")
    return "\n".join(lines)


def _client_summary(a: BriefAnalysis) -> str:
    """Client-facing. Deliberately excludes risk/feasibility scores, blockers, reviewer names and notes."""
    L = [f"# Project Summary — {a.title}", "", f"**Domain:** {a.domain}", "", "This summary contains only what is stated in your brief, plus the questions we still need answered. Nothing here is a commitment until confirmed.", "", "## 1. Project overview"]
    overview = a.sections[0].evidence if a.sections else []
    L += [f"> {e}" for e in overview] or ["Not stated in the brief."]
    L += ["", "## 2. Confirmed requirements (from your brief)"]
    for i, r in enumerate(a.requirements, 1):
        L += [f"{i}. {r.text}", f"   - Your words: “{r.evidence}”"]
    if not a.requirements:
        L.append("No requirements could be confirmed from the brief.")
    scope_reqs = [r for r in a.requirements if r.category == "Scope"]
    later = [r for r in scope_reqs if re.search(DEFERRED_RE, r.text, re.I)]
    in_scope = [r.text for r in scope_reqs if r not in later] + [d.name for d in a.deliverables]
    L += ["", "## 3. Scope supported by your brief"]
    L += [f"- In scope: {t}" for t in dict.fromkeys(in_scope)] + [f"- Later phase: {r.text}" for r in later]
    if not in_scope and not later:
        L.append("- Nothing has been identified as in scope yet.")
    L += ["", "## 4. Budget and timeline"]
    for label, summary, verified, present in (("Budget", a.budget_summary, a.budget_verified, a.budget_present), ("Timeline", a.timeline_summary, a.timeline_verified, a.timeline_present)):
        if present and verified:
            L.append(f"- **{label}:** {summary} (stated in your brief)")
        elif present:  # never print a figure the client did not write
            L.append(f"- **{label}:** not stated in your brief — *please confirm your {label.lower()} in writing.*")
        else:
            L.append(f"- **{label}:** not stated — *please provide.*")
    L += ["", "## 5. Dependencies"]
    for d in a.dependencies:
        L += [f"- {d.name}", f"  - Your words: “{d.evidence}”" if d.evidence else "  - Source: not stated"]
    if not a.dependencies:
        L.append("- No external dependencies were named in the brief.")
    def client_question(q) -> str:
        if "entered by the reviewer" in q.reason:  # do not leak reviewer-entered figures to the client
            what = "budget" if q.category == "Commercial" else "delivery window"
            return f"Please confirm your {what} in writing."
        return q.question
    questions = [client_question(q) for q in a.clarifications]
    L += ["", "## 6. Questions we need you to answer"]
    L += [f"{i}. {q}" for i, q in enumerate(questions, 1)] or ["No open questions."]
    L += ["", "## 7. Assumptions", "- No requirement, price, date or approval has been assumed beyond what is quoted above.", "- Anything marked “needs your confirmation” is treated as unconfirmed.", "", "## 8. Items requiring your confirmation"]
    pending = questions
    L += [f"- {p}" for p in pending] or ["- None at this time."]
    return "\n".join(L)


def _pdf(title: str, blocks: list[tuple[str, bool]], filename: str) -> StreamingResponse:
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    _, height = letter
    state = {"y": height - 48}
    pdf.setTitle(title)

    def line(text: str, bold: bool):
        if state["y"] < 56:
            pdf.showPage()
            state["y"] = height - 48
        pdf.setFont("Helvetica-Bold" if bold else "Helvetica", 12 if bold else 10)
        pdf.drawString(42, state["y"], text)
        state["y"] -= 17 if bold else 14

    for text, bold in blocks:
        safe = text.encode("cp1252", "replace").decode("cp1252")
        if bold:
            state["y"] -= 6
        for chunk in textwrap.wrap(safe, 95 if not bold else 80) or [""]:
            line(chunk, bold)
    pdf.save()
    buffer.seek(0)
    return StreamingResponse(buffer, media_type="application/pdf", headers={"Content-Disposition": f"attachment; filename={filename}"})


def _md_to_blocks(md: str) -> list[tuple[str, bool]]:
    blocks: list[tuple[str, bool]] = []
    for raw in md.split("\n"):
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            blocks.append((stripped.lstrip("# ").strip(), True))
        elif stripped.startswith(">"):
            blocks.append(("    " + re.sub(r"[*_`]", "", stripped.lstrip("> ").strip()), False))
        else:
            blocks.append((re.sub(r"[*_`]", "", raw).rstrip(), False))
    return blocks


@router.get("/{analysis_id}/export/markdown", response_class=PlainTextResponse)
async def export_markdown(analysis_id: str, snapshot_id: str | None = None):
    return PlainTextResponse(_markdown(await _target(analysis_id, snapshot_id)), media_type="text/markdown", headers={"Content-Disposition": "attachment; filename=briefready-review.md"})


@router.get("/{analysis_id}/export/client-summary", response_class=PlainTextResponse)
async def export_client_summary(analysis_id: str, snapshot_id: str | None = None):
    return PlainTextResponse(_client_summary(await _target(analysis_id, snapshot_id)), media_type="text/markdown", headers={"Content-Disposition": "attachment; filename=briefready-client-summary.md"})


@router.get("/{analysis_id}/export/client-summary-pdf")
async def export_client_summary_pdf(analysis_id: str, snapshot_id: str | None = None):
    a = await _target(analysis_id, snapshot_id)
    return _pdf(f"Project Summary - {a.title}", _md_to_blocks(_client_summary(a)), "briefready-client-summary.pdf")


@router.get("/{analysis_id}/export/pdf")
async def export_pdf(analysis_id: str, snapshot_id: str | None = None):
    a = await _target(analysis_id, snapshot_id)
    return _pdf(a.title, _md_to_blocks(_markdown(a)), "briefready-review.pdf")
