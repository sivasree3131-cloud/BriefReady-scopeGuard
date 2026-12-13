import hashlib
import re
from datetime import datetime, timezone

from models.brief import (
    BriefAnalysis, BriefMetrics, BriefSection, Clarification, Deliverable, Dependency, Requirement, RiskItem,
)

ENGINE_VERSION = "r7-2026-12-13"
print(f"[scopeGuard] analyzer {ENGINE_VERSION} loaded from {__file__}", flush=True)

SECTION_DEFS = [
    ("overview", "1. Project Overview & Context", "Problem statement, client background, target audience, core objectives"),
    ("outcomes", "2. Measurable Outcomes & Acceptance Tests", "Quantifiable success metrics, verifiable acceptance criteria"),
    ("deliverables", "3. Scope Deliverables & Boundaries", "In-scope features vs. out-of-scope items, screen vs. feature distinction"),
    ("timeline", "4. Timeline & Critical Path Milestones", "Fixed target dates, milestone breakdowns, feasibility confidence"),
    ("budget", "5. Budget & Commercial Feasibility", "Stated budget range, cost driver analysis, contingency buffers"),
    ("brand", "6. Brand, Design & Content Guidelines", "Tone of voice, existing UI design system status, assets needed"),
    ("benchmarks", "7. References, Benchmarks & Anti-Patterns", "Competitor models, user journeys to emulate or avoid"),
    ("technical", "8. Technical Architecture & Compliance", "Integrations, hosting, compliance, accessibility, and security"),
    ("governance", "9. Governance, Approvals & Communication", "Sign-off authority, ownership, cadence, and approval blockers"),
    ("criteria", "10. Scoring, Risk Matrix & Feasibility Verdict", "Weighted feasibility score, risk audit by category, final verdict"),
]

STANDARDS = [("HIPAA", r"\bhipaa\b"), ("GDPR", r"\bgdpr\b"), ("PCI-DSS", r"\bpci(?:[- ]?dss)?\b"), ("SOC 2", r"\bsoc ?2\b"), ("COPPA", r"\bcoppa\b"), ("FERPA", r"\bferpa\b")]
COMPLIANCE_WORDS = ("security", "hipaa", "gdpr", "pci", "soc 2", "soc2", "coppa", "ferpa", "compliance", "compliant", "privacy", "encrypt")
VAGUE_HINTS = {
    "real-time": "What maximum end-to-end latency counts as \"real-time\" (for example under 2 seconds at the 95th percentile), and how will it be tested?",
    "high-throughput": "What peak volume must the system handle (for example transactions per second), and what load test proves it?",
    "fast": "What response-time target defines \"fast\" for the key user actions, and how will it be measured?",
    "scalable": "What user or data volume must the system scale to at launch and in year one?",
    "easy": "What task-completion rate or time defines \"easy\" for the main user journey?",
    "simple": "What task-completion rate or time defines \"simple\" for the main user journey?",
    "intuitive": "What usability result (for example task success rate in a user test) defines \"intuitive\"?",
    "seamless": "Which steps or hand-offs must be removed or automated for the experience to count as \"seamless\"?",
    "user-friendly": "What usability result defines \"user-friendly\" for the target users?",
    "robust": "What availability or error-rate target defines \"robust\"?",
    "best": "What benchmark or competitor defines \"best\" here, and on which measurable dimension?",
    "modern": "Which reference products or design standards define \"modern\" for this brief?",
}
MODAL_RE = re.compile(r"^(?P<prefix>.*?\b(?:must(?:\s+also)?|should(?:\s+also)?|shall|will|needs?\s+to|needs?|can|requires?)\s+)(?P<rest>.+)$", re.I | re.S)
CLAUSE_SPLIT = re.compile(r",\s+and\s+(?=(?:[\w-]+\s+){0,5}?(?:must|should|shall|will|needs?|are|is)\b)|;\s+", re.I)
VERBS = "integrate|support|include|provide|allow|enable|offer|send|generate|track|display|let|have|use|meet|encrypt|sync|handle|process|store|log|audit|notify|export|import|show|record|assess|recommend|receive|keep|ensure|comply|reconcile|route|dispatch|book|schedule|manage|calculate|create|build|launch"
ITEM_SPLIT = re.compile(rf",\s+(?:and\s+)?|\s+and\s+(?=(?:{VERBS})\b)", re.I)
TRIGGERS = ("we want", "the client", "build", "create", "need", "must", "should", "launch", "support", "allow", "enable", "provide", "include", "integrat", "users", "system", "critical", "want", "looking for", "require", "shall", "sync")


def _id(prefix: str, seed: str) -> str:
    return f"{prefix}_{hashlib.sha1(_norm(seed).encode()).hexdigest()[:10]}"


def _norm(value: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9$ ]", " ", value.lower())).strip()


def _has(text: str, words: tuple[str, ...]) -> bool:
    lowered = text.lower()
    for word in words:
        pattern = (r"\b" if word[0].isalnum() else "") + re.escape(word)
        if re.search(pattern, lowered):
            return True
    return False


def _sentences(source: str) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    # also split "phase.The platform" (full stop glued to the next sentence, no space)
    for part in re.split(r"(?<=[.!?])\s+|(?<=[a-z][.!?])(?=[A-Z][a-z])|\n+", source):
        value = part.strip().lstrip("-•*").strip()
        key = _norm(value)
        if len(value) >= 12 and key not in seen:
            result.append(value)
            seen.add(key)
    return result


def _category(text: str) -> str:
    if _has(text, COMPLIANCE_WORDS + ("audit",)):
        return "Compliance"
    if re.search(r"\blatency\b|\bthroughput\b|\buptime\b|\bavailability\b|\bresponse time\b|\bp9\d\b|\bpercentile\b|\b\d+(?:\.\d+)?\s*-?\s*(?:ms|milliseconds?|seconds?)\b", text, re.I):
        return "Performance"
    if re.search(r"\bsandbox\b|\bcredentials?\b|\bapi keys?\b|\btest data\b", text, re.I) or (re.search(INTEG_OWNER, text, re.I) and re.search(INTEG_CONTEXT, text, re.I)):
        return "Integration"
    if re.search(r"\bmilestones?\b|\bweeks?\s*\d+\s*(?:[-–]\s*\d+)?\s*[:\-–]", text, re.I):
        return "Delivery"
    if re.search(SCOPE_STATEMENT, text, re.I):
        return "Scope"
    if re.search(r"\bowner\b|\bresponsible for\b|\bsign-?off\b|\bstakeholder\b|\bapprov(?:e|al|er)\b", text, re.I):
        return "Governance"
    if re.search(r"\bbudget\b|\bcontingency\b|\$\s?\d", text, re.I) and not re.search(r"\b(?:weeks?|months?|launch|deadline)\b", text, re.I):
        return "Commercial"
    if _has(text, ("payment", "billing", "settlement", "checkout", "stripe", "invoice", "reconciliation")):
        return "Commerce"
    if _has(text, ("integrat", "api", "sync", "webhook", "third-party", "erp", "lti")):
        return "Integration"
    if _has(text, ("deadline", "week", "month", "launch", "urgent")):
        return "Delivery"
    if _has(text, ("budget", "$", "cost", "price", "fund")):
        return "Commercial"
    if _has(text, ("design", "brand", "visual", "content", "copy")):
        return "Experience"
    return "Product"


def _priority(text: str) -> str:
    if _has(text, ("must", "required", "critical", "shall") + COMPLIANCE_WORDS):
        return "high"
    if re.search(SCOPE_STATEMENT, text, re.I):  # phase boundaries decide what is in the estimate
        return "medium"
    if re.search(r"\bmilestones?\b|\bweeks?\s*\d+\s+\w", text, re.I):  # fixed delivery dates are commitments, never low
        return "high"
    return "medium" if _has(text, ("should", "need", "support", "integrat")) else "low"


def _requirement_type(text: str) -> str:
    if _category(text) in ("Performance", "Governance", "Scope", "Delivery") or (_category(text) in ("Integration", "Commercial") and not _has(text, ("must", "should", "support", "integrate", "sync", "provide"))):
        return "constraint"
    if _has(text, ("security", "hipaa", "gdpr", "pci", "coppa", "ferpa", "soc 2", "soc2", "compliance", "compliant", "encrypt", "audit", "privacy", "deadline", "budget", "launch", "weeks", "months", "critical", "accessib", "wcag", "within")):
        return "constraint"
    if _has(text, ("screen", "screens", "page", "pages", "dashboard", "portal", "view", "views", "flow", "form", "console")):
        return "screen"
    return "feature"


def _split_clauses(sentence: str) -> list[tuple[str, str]]:
    """Return (requirement_text, evidence). Evidence is always the full, exact client sentence."""
    out: list[tuple[str, str]] = []
    for clause in CLAUSE_SPLIT.split(sentence):
        clause = clause.strip().rstrip(".!?").strip()
        if not clause:
            continue
        match = MODAL_RE.match(clause)
        if match:
            prefix, rest = match.group("prefix"), match.group("rest")
            items = [i.strip() for i in ITEM_SPLIT.split(rest) if i.strip()]
            verb_list = len(items) >= 2 and all(re.match(rf"(?:{VERBS})\b", i, re.I) for i in items)
            noun_list = len(items) >= 3 and re.search(r"\b(?:need|needs|include|includes|requires?)\s*$", prefix, re.I) is not None and not any(re.match(rf"(?:{VERBS})\b", i, re.I) for i in items)
            if verb_list or noun_list:
                out.extend((f"{prefix.strip()} {i}", sentence) for i in items)
                continue
        out.append((clause, sentence))
    return [(text[0].upper() + text[1:], ev) for text, ev in out]


def _amount(sentence: str) -> str | None:
    num = r"\$\s?\d[\d,]*(?:\.\d+)?\s?[kKmM]?"
    m = re.search(rf"{num}(?:\s*(?:-|–|—|to)\s*(?:{num}|\d[\d,]*(?:\.\d+)?\s?[kKmM]?))?", sentence)
    return m.group(0).strip() if m else None


def _duration(sentence: str) -> tuple[str | None, float | None]:
    m = re.search(r"\b(\d+)(?:\s*[-–]\s*(\d+))?\s*(business\s+)?(week|month|day)s?\b", sentence, re.I)
    if not m:
        return None, None
    n = int(m.group(2) or m.group(1))
    unit = m.group(4).lower()
    weeks = n * (1 if unit == "week" else 4.345 if unit == "month" else 1 / 7)
    return m.group(0).strip(), weeks


def _standards(text: str) -> list[str]:
    return [name for name, pattern in STANDARDS if re.search(pattern, text, re.I)]


def _integration_target(sentence: str) -> str:
    m = re.search(r"\b(?:integrat\w*|sync\w*)\b[^.,;]*?\bwith\s+(?:the\s+|a\s+)?([^,.;]+?)(?:\s+(?:and|to)\b|[,.;]|$)", sentence, re.I)
    if m:
        return m.group(1).strip()
    m = re.search(r"((?:[A-Z][\w.\-]*\s)+(?:\d+(?:\.\d+)*\s)?)integration", sentence)
    name = re.sub(r"^(?:the|a|an|our|this|that|your)(?:\s+|$)", "", m.group(1).strip(), flags=re.I) if m else ""
    return name if len(name) > 2 else "the external system (not named in the brief)"


INTEG_CONTEXT = r"integrat|\bapi\b|\bapis\b|\berp\b|\bvendor\b|\bsandbox\b|\brails?\b|\bthird-party\b|\blti\b|\bsync|\bconnector\b|\bconnection\b|\binterface\b|\bgateway\b|\bcore banking\b|\biso ?\d{3,5}\b|\bswift\b|\bcredentials?\b|\btest data\b"
INTEG_OWNER = (
    r"\b(?:integration|api|vendor|sandbox|erp|system|rails?|partner|connector|gateway)\s+(?:owner|lead|contact|manager|champion)\b"
    r"|\bowner\s*(?:is|will be|:|-|–)\s*\S+"
    r"|\b(?:owned|managed|maintained|supported|handled|run|operated|provided)\s+by\s+\S+"
    r"|\b(?:owns|manages|maintains|handles|operates|will own|will manage|will maintain|is responsible for|are responsible for|is accountable for|leads)\b"
    r"|\bpoint of contact\b|\bresponsible for\b"
)
ACCESS_TERMS = r"\bsandbox\b|\bcredentials?\b|\bapi keys?\b|\btokens?\b|\btest (?:data|environments?|accounts?|tenants?)\b|\b(?:api|system|vendor|erp|integration|environment)\s+access\b"
TIME_EXPR = (
    r"\b(?:in|by|from|before|on|within|during|after|at)\s+(?:the\s+)?(?:(?:first|second|third|1st|2nd|3rd)\s+(?:week|sprint|month)|(?:week|wk|day|sprint|month)\s*\d+|\d+\s*(?:business\s+)?(?:days?|weeks?))"
    r"|\b(?:week|wk|day|sprint)\s*\d+\b|\bkick-?off\b|\bday one\b"
    r"|\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}\b|\b\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b"
    r"|\bnext\s+(?:week|month)\b|\bimmediately\b|\balready (?:available|provided|issued|in place)\b|\bavailable now\b"
)
SCOPE_PRIORITY = (
    r"\blaunch[- ]critical\b|\bmust[- ]haves?\b|\bnice[- ]to[- ]haves?\b|\bmvp\b|\bout[- ]of[- ]scope\b|\bin[- ]scope\b|\bdeferred?\b|\bdefer(?:ring)?\b|\bpostpone\w*\b"
    r"|\blater phase\b|\bphase\s*(?:\d|one|two|three)\b|\bfirst phase\b|\bsecond phase\b|\brelease\s*[12]\b|\bv[12]\b|\bde-?scoped?\b|\bpriority\s*[123]\b|\bp[012]\b|\bpriorit(?:y|ies|ise|ize)\b"
    r"|\bpost-?launch\b|\bafter launch\b|\bstretch goals?\b|\bcan wait\b|\bnot (?:required|needed) (?:for|at) launch\b|\bfirst release (?:includes|will include|covers|contains|is limited to|only)\b|\bship(?:s|ping)? first\b"
)


COMPLIANCE_OWNER = r"\b(?:compliance|security|audit|governance|regulatory|data[- ]protection|risk)\s+(?:owner|lead|officer|manager|contact|champion)\b|\bciso\b|\bdpo\b|\baccountable\b|\b(?:compliance|security|audit|regulatory)\b[^.]{0,40}\b(?:owned|managed|handled|led|overseen)\s+by\b|\b(?:responsible|accountable)\s+for\s+(?:the\s+)?(?:compliance|security|audit)|\b(?:compliance|security|audit|risk)\s+team\s+(?:owns|will own|is responsible|manages|handles|leads)\b|\b(?:owns|will own|owned|leads|will lead|handles|will handle|manages|will manage|oversees|will oversee|signs off on|will sign off on)\s+(?:the\s+)?(?:\w+\s+){0,2}(?:compliance|security|audit|regulatory)\b|\b(?:compliance|security|audit|regulatory)\s+(?:sign-?off|approval|review)\s+(?:by|from|is with)\b"
MILESTONES = r"\bmilestones?\b|\bphase\s*(?:\d|one|two|three)\b|\bsprint\s*\d|\bweeks?\s*\d+\s*(?:[-–]\s*\d+)?\s*[:\-–]"
BUDGET_INCLUSIONS = r"\b(?:contingency|buffer|reserve|includes?|inclusive|excludes?|excluding|breakdown|allocated|allocation|split|third-party (?:costs|fees)|licen[cs]\w+|infrastructure|hosting)\b"
REQUIREMENT_MODALS = r"\b(?:must|should|shall|needs?|requires?)\b"


SCOPE_STATEMENT = r"\bphase\s*(?:\d|one|two|three)\b|\bmvp\b|\bout[- ]of[- ]scope\b|\blaunch[- ]critical\b|\blater phase\b|\bdeferred?\b|\bmust[- ]haves?\b|\bnice[- ]to[- ]haves?\b"


def _is_answer(sentence: str) -> bool:
    """A sentence that answers a review question (owner, milestones, access date, budget inclusions) is evidence, not a requirement."""
    if re.search(REQUIREMENT_MODALS, sentence, re.I):
        return False
    if re.search(r"\bmilestones?\b|\bweeks?\s*\d+\s*(?:[-–]\s*\d+)?\s*[:\-–]", sentence, re.I) or re.search(COMPLIANCE_OWNER, sentence, re.I):
        return True
    if re.search(INTEG_CONTEXT, sentence, re.I) and re.search(INTEG_OWNER, sentence, re.I):
        return True
    if re.search(ACCESS_TERMS, sentence, re.I) and re.search(TIME_EXPR, sentence, re.I):
        return True
    return bool(re.search(r"\bbudget\b|\$\s?\d", sentence, re.I) and re.search(BUDGET_INCLUSIONS, sentence, re.I))


def _first(pattern: str, items: list[str]) -> str | None:
    return next((x for x in items if re.search(pattern, x, re.I)), None)


THRESHOLD_PATTERNS = {
    "latency": r"\b\d+(?:\.\d+)?\s*-?\s*(?:ms|milliseconds?|seconds?|secs?)\b|\bp9[0-9]\b|\bpercentile\b",
    "volume": r"\b\d[\d,.]*\s*[kKmM]?\s*(?:tps|rps|transactions?|requests?|orders?|messages?|events?)\s*(?:per|/)\s*(?:second|sec|minute|min|hour|day)\b",
    "scale": r"\b\d[\d,.]*\s*[kKmM]?\+?\s*(?:concurrent|users|customers|merchants|accounts|drivers|students)\b",
    "usability": r"\b\d{1,3}\s*%|\btask (?:success|completion)\b|\busability test\b|\bsus score\b",
    "uptime": r"\b99(?:\.\d+)?\s*%|\buptime\b|\bavailability\b",
}
TERM_KIND = {"real-time": "latency", "fast": "latency", "high-throughput": "volume", "scalable": "scale", "easy": "usability", "simple": "usability", "intuitive": "usability", "seamless": "usability", "user-friendly": "usability", "robust": "uptime"}


def _threshold_given(term: str, raw: str) -> bool:
    kind = TERM_KIND.get(term)
    return bool(kind and re.search(THRESHOLD_PATTERNS[kind], raw, re.I))


DEFERRED_RE = r"\blater phase\b|\bdeferred?\b|\bout[- ]of[- ]scope\b|\bpost-?launch\b|\bafter launch\b|\bnice[- ]to[- ]haves?\b|\bphase\s*(?:[2-9]|two|three)\b|\bsecond phase\b"


def _milestones(sentence: str) -> list[tuple[int, str]]:
    """'week 4 design sign-off, week 9 beta' -> [(4, 'design sign-off'), (9, 'beta')]."""
    out = []
    for m in re.finditer(r"\bweeks?\s*(\d+)\s*[:\-–]?\s*([^,;.:]+?)(?=\s*(?:,|;|\.|\band\s+weeks?\s*\d|$))", sentence, re.I):
        label = m.group(2).strip()
        if label and not re.match(r"(?:is|are|will|must|should)\b", label, re.I):
            out.append((int(m.group(1)), label))
    return out


def risk_score_calc(scores: list[int]) -> dict:
    """Single source of truth for the risk score. Used by the analyzer and the audit endpoint."""
    if not scores:
        return {"max": 0, "average": 0.0, "weighted_max": 0.0, "weighted_average": 0.0, "raw": 0.0, "score": 0}
    top, avg = max(scores), sum(scores) / len(scores)
    raw = 0.6 * top + 0.4 * avg
    return {"max": top, "average": round(avg, 2), "weighted_max": round(0.6 * top, 2), "weighted_average": round(0.4 * avg, 2), "raw": round(raw, 2), "score": min(100, round(raw))}


def risk_basis_text(scores: list[int], score: int) -> str:
    c = risk_score_calc(scores)
    return (f"Risk score {score}/100 = 60% x highest single risk ({c['max']}) + 40% x average of all {len(scores)} risks ({c['average']:g}) "
            f"= {c['weighted_max']:g} + {c['weighted_average']:g} = {c['raw']:g}, rounded to {score}. Severity rule: 70+ high, 40-69 medium, below 40 low.")


def content_hash(a: BriefAnalysis) -> str:
    material = "|".join([_norm(a.raw_brief), _norm(a.budget_summary), _norm(a.timeline_summary)] + sorted(_norm(r.text) for r in a.requirements))
    return hashlib.sha1(material.encode()).hexdigest()[:16]


def analyze_brief(raw_brief: str, title: str | None, domain: str | None, budget: str | None, timeline: str | None, review_id: str | None = None) -> BriefAnalysis:
    sentences = _sentences(raw_brief) or [raw_brief.strip()]
    normalized_raw = _norm(raw_brief)

    # ---- budget & timeline signals (verified = present in the client's own words)
    budget_sentence = next((s for s in sentences if re.search(r"\$\s?\d|\bbudget\b|\bcosts?\b|\bfunding\b|\bfunded\b", s, re.I)), None)
    budget_text = (budget or "").strip() or None
    if budget_text:
        budget_verified = _norm(budget_text) in normalized_raw or any(_amount(s) and _norm(_amount(s) or "") in _norm(budget_text) for s in sentences)
        budget_evidence = next((s for s in sentences if _norm(budget_text) in _norm(s)), None) or (budget_sentence if budget_verified else None)
        budget_summary = budget_text
    elif budget_sentence:
        budget_verified, budget_evidence, budget_summary = True, budget_sentence, _amount(budget_sentence) or budget_sentence
    else:
        budget_verified, budget_evidence, budget_summary = False, None, "Not stated by client"
    budget_present = budget_summary != "Not stated by client"

    timeline_sentence = next((s for s in sentences if re.search(r"\b\d+\s*(?:[-–]\s*\d+\s*)?(?:business\s+)?(?:week|month|day)s?\b|\bdeadline\b|\blaunch\b|\basap\b|\burgent\b|\bimmediately\b", s, re.I)), None)
    timeline_text = (timeline or "").strip() or None
    if timeline_text:
        typed_weeks = _duration(timeline_text)[1]
        same_duration = [x for x in sentences if typed_weeks is not None and _duration(x)[1] == typed_weeks]
        week_n = [x for x in sentences if typed_weeks is not None and re.search(rf"\bweeks?\s*{int(typed_weeks)}\b", x, re.I) and re.search(r"\b(?:launch|go-?live|deliver\w*|release|deadline|complete\w*)\b", x, re.I)]
        timeline_verified = _norm(timeline_text) in normalized_raw or bool(same_duration) or bool(week_n)
        timeline_evidence = next((x for x in sentences if _norm(timeline_text) in _norm(x)), None) or (same_duration[0] if same_duration else None) or (week_n[0] if week_n else None)
        timeline_summary = timeline_text
    elif timeline_sentence:
        timeline_verified, timeline_evidence = True, timeline_sentence
        timeline_summary = _duration(timeline_sentence)[0] or timeline_sentence
    else:
        timeline_verified, timeline_evidence, timeline_summary = False, None, "Not stated by client"
    timeline_present = timeline_summary != "Not stated by client"
    _, weeks = _duration(timeline_text or timeline_sentence or "")
    urgent_words = bool(re.search(r"\b(urgent|asap|immediately)\b", f"{timeline_text or ''} {timeline_sentence or ''}", re.I))
    urgent = urgent_words or (weeks is not None and weeks <= 4)

    inferred_domain = domain or ("Healthcare" if _has(raw_brief, ("hipaa", "patient", "clinical", "telehealth")) else "FinTech" if _has(raw_brief, ("payment", "bank", "settlement", "fintech")) else "E-Commerce" if _has(raw_brief, ("checkout", "cart", "shop", "inventory")) else "EdTech" if _has(raw_brief, ("student", "course", "learning", "school")) else "General Product")

    # ---- requirements (one per distinct clause, evidence = exact client sentence)
    requirements: list[Requirement] = []
    seen: set[str] = set()
    for sentence in sentences:
        captured = _is_answer(sentence) or bool(re.search(SCOPE_STATEMENT, sentence, re.I)) or bool(re.search(r"\bsecurity controls?\b", sentence, re.I))
        if not (_has(sentence, TRIGGERS) or captured):
            continue
        for text, evidence in _split_clauses(sentence):
            key = _norm(text)
            if len(key) < 8 or key in seen:
                continue
            seen.add(key)
            requirements.append(Requirement(id=_id("req", text), text=text, evidence=evidence, category=_category(text), requirement_type=_requirement_type(text), priority=_priority(text), confidence=92 if len(text) > 24 else 78))

    # ---- answers already present in the client's text (a question is only asked for what is still missing)
    milestone_evidence = _first(r"\bmilestones?\b|\bphase\s*(?:\d|one|two|three)\b|\bsprint\s*\d|\bweeks?\s*\d+\s*(?:[-–]\s*\d+)?\s*[:\-–]", sentences)
    scope_priority_evidence = _first(SCOPE_PRIORITY, sentences)
    owner_evidence = _first(COMPLIANCE_OWNER, sentences)
    controls_evidence = _first(r"\bencrypt\w*|\bmfa\b|\bmulti-?factor\b|\btwo-?factor\b|\b2fa\b|\brbac\b|\brole-based\b|\baccess controls?\b|\baudit (?:logs?|logging|trails?)\b|\blogging\b|\bmonitoring\b|\bsiem\b|\btls\b|\bssl\b|\bmtls\b|\boauth\b|\bjwt\b|\baes-?\d*\b|\bhsm\b|\bvault\b|\bhash(?:ed|ing)\b|\bfirewall\b|\bzero[- ]trust\b|\bsegmentation\b|\bvulnerability (?:scan|test)\w*|\bpen(?:etration)?[- ]test\w*|\bkey management\b|\btokeni[sz]ation\b|\bleast privilege\b|\bsso\b|\bsegregation of duties\b|\bimmutable\b|\bsoc ?2 type\b|\biso ?27001\b|\bsecurity controls?\s*(?:are|include|includes|:|-|–)\s*\S+", sentences)
    integ_sentences = [x for x in sentences if re.search(INTEG_CONTEXT, x, re.I)]
    integ_owner_evidence = _first(r"\b(?:integration|api|vendor|sandbox|erp|system|rails?|partner|connector|gateway)\s+(?:owner|lead|contact|manager|champion)\b", sentences) or _first(INTEG_OWNER, integ_sentences)
    integ_access_evidence = next((x for x in sentences if (re.search(ACCESS_TERMS, x, re.I) or (re.search(r"\baccess\b", x, re.I) and re.search(INTEG_CONTEXT, x, re.I))) and re.search(TIME_EXPR, x, re.I)), None)
    budget_alloc_evidence = _first(r"(?=.*(?:\$|\bbudget\b|\bcosts?\b))(?=.*\b(?:contingency|buffer|reserve|includes?|inclusive|excludes?|excluding|breakdown|allocated|allocation|split|third-party (?:costs|fees)|licen[cs]\w+|infrastructure|hosting)\b)", sentences) if budget_present else None

    # ---- risks
    risks: list[RiskItem] = []

    def add_risk(category: str, title_text: str, description: str, severity: str, score: int, evidence: str | None, mitigation: str) -> None:
        if any(r.category == category and r.title == title_text for r in risks):
            return
        severity = "high" if score >= 70 else "medium" if score >= 40 else "low"  # one rule everywhere: 70+ high, 40-69 medium, below 40 low
        risks.append(RiskItem(id=_id("risk", f"{category}|{title_text}"), category=category, title=title_text, description=description, severity=severity, score=score, evidence=evidence, evidence_status="verified" if evidence else "absence", mitigation=mitigation))

    compliance_evidence = next((s for s in sentences if _has(s, COMPLIANCE_WORDS)), None)
    compliance_resolved = bool(compliance_evidence and owner_evidence and controls_evidence)
    if compliance_evidence and compliance_resolved:
        add_risk("Compliance", "Compliance owner and controls stated", "The client named an accountable owner and specific security controls.", "low", 24, owner_evidence, "Turn the stated controls into acceptance tests and record the evidence.")
    elif compliance_evidence:
        missing = [m for m, ok in (("an accountable compliance owner", owner_evidence), ("the specific security controls", controls_evidence)) if not ok]
        add_risk("Compliance", "Regulated or security-sensitive scope", f"The brief names a compliance or security concern but does not state {' or '.join(missing)}.", "high", 88, compliance_evidence, "Confirm the governing standard, data classification, audit owner, and test evidence before approval.")
    if timeline_present:
        if milestone_evidence and not urgent:
            add_risk("Delivery", "Delivery milestones stated", "The client supplied milestones; confirm the dates and who owns each one.", "low", 28, milestone_evidence, "Lock the milestone dates in writing and track them.")
        elif milestone_evidence:
            add_risk("Delivery", "Compressed delivery window", "The window is very short, but the client supplied milestones.", "medium", 60, milestone_evidence, "Confirm the milestone dates are fixed and agree which scope can slip.")
        else:
            add_risk("Delivery", "Compressed delivery window" if urgent else "Timeline needs critical-path validation", "The stated delivery signal should be decomposed into milestones and dependency dates.", "high" if urgent else "medium", 84 if urgent else 58, timeline_evidence, "Agree a milestone plan and explicitly trade scope before committing to the date.")
        if not timeline_verified:
            add_risk("Delivery", "Timeline not verified in client evidence", "The timeline was entered by the reviewer but does not appear in the client's own words.", "medium", 50, None, "Ask the client to confirm the delivery window in writing.")
    else:
        add_risk("Delivery", "Timeline is not stated", "No client-provided delivery date or duration was found.", "medium", 52, None, "Ask for target launch date, fixed milestones, and any immovable external dates.")
    if not budget_present:
        add_risk("Commercial", "Budget is not stated", "No client-provided budget or commercial range was found.", "medium", 48, None, "Ask for a range, funding constraints, and whether third-party costs are included.")
    else:
        if budget_alloc_evidence:
            add_risk("Commercial", "Budget allocation stated", "The client described what the budget covers.", "low", 20, budget_alloc_evidence, "Confirm the inclusions and contingency in the statement of work.")
        else:
            add_risk("Commercial", "Budget boundary needs validation", "A commercial signal exists, but the cost drivers and contingency are not yet explicit.", "low", 34, budget_evidence, "Confirm what is included: discovery, integrations, compliance work, QA, hosting, and contingency.")
        if not budget_verified:
            add_risk("Commercial", "Budget not verified in client evidence", "The budget was entered by the reviewer but does not appear in the client's own words.", "medium", 46, None, "Ask the client to confirm the budget in writing.")

    feature_count = sum(1 for r in requirements if r.requirement_type == "feature")
    screen_count = sum(1 for r in requirements if r.requirement_type == "screen")
    constraint_count = sum(1 for r in requirements if r.requirement_type == "constraint")
    work_units = feature_count * 1.0 + screen_count * 0.75   # constraints are not build items; screens weigh less than features
    density = (work_units / weeks) if weeks else None
    if len(requirements) == 0:
        add_risk("Scope", "Brief lacks actionable requirements", "The source does not contain enough actionable requirement language to estimate delivery.", "high", 80, None, "Ask for user, outcome, workflow, and acceptance details before estimating.")
    elif feature_count + screen_count > 12:  # build items only; stated answers and constraints do not add scope
        add_risk("Scope", "High requirement density", "The brief contains many distinct requirement signals; prioritize a first release before approval." if not scope_priority_evidence else "Many requirements, but the client has stated priorities.", "medium" if scope_priority_evidence else "high", 35 if scope_priority_evidence else 78, next((r.evidence for r in requirements if r.priority == "high"), requirements[0].evidence), "Separate launch-critical features from later phases and confirm the out-of-scope list.")
    if density is not None and density > 1.0:
        add_risk("Scope", "Scope may not fit the stated window", f"About {work_units:g} build units (features and screens, weighted) are named for roughly {weeks:g} weeks.", "high" if density > 1.5 and not scope_priority_evidence else "medium", 35 if scope_priority_evidence else 76 if density > 1.5 else 56, timeline_evidence, "Prioritize launch-critical items or extend the window before committing.")

    conflicts: list[tuple[Requirement, Requirement]] = []
    for i, first in enumerate(requirements):
        for second in requirements[i + 1:]:
            a_t, b_t = _norm(first.text), _norm(second.text)
            for pos, neg in ((a_t, b_t), (b_t, a_t)):
                if re.search(r"\b(?:not|never|no)\b", neg) and not re.search(r"\b(?:not|never|no)\b", pos):
                    stripped = re.sub(r"\b(?:not|never|no)\b ?", "", neg)
                    core = lambda t: set(re.sub(r"\b(?:must|should|shall|will|also|the|a|an|it|app|system|platform|product)\b", " ", t).split())
                    if core(pos) and len(core(pos) & core(stripped)) / max(len(core(pos) | core(stripped)), 1) >= 0.7:
                        conflicts.append((first, second))
    for first, second in conflicts[:1]:
        add_risk("Scope", "Conflicting requirements", f"Two statements appear to contradict each other: \"{first.text}\" and \"{second.text}\".", "high", 82, first.evidence, "Ask the client which statement is correct before estimating.")

    dependency_evidence = next((s for s in sentences if _has(s, ("integrat", "api", "sync", "vendor", "third-party", "erp", "lti"))), None)
    target = _integration_target(dependency_evidence) if dependency_evidence else ""
    if dependency_evidence and integ_owner_evidence and integ_access_evidence:
        add_risk("Dependencies", "External dependency has an owner and access plan", f"The client named an owner and when access to {target} will be available.", "low", 22, integ_owner_evidence, "Confirm the sandbox, rate limits, and fallback behavior.")
    elif dependency_evidence:
        add_risk("Dependencies", "External dependency needs an owner", f"Integration with {target} is named without a confirmed access or ownership plan.", "medium", 64, dependency_evidence, "Name the system owner, access path, sandbox, rate limits, and fallback behavior.")

    vague_terms: list[str] = []
    vague_evidence = None
    for s in sentences:
        if re.search(r"\d|%|\bseconds?\b|\bms\b", s):
            continue
        for term in VAGUE_HINTS:
            if re.search(rf"(?<![\w-]){re.escape(term)}(?![\w-])", s, re.I) and term not in vague_terms and not _threshold_given(term, raw_brief):
                vague_terms.append(term)
                vague_evidence = vague_evidence or s
    if vague_terms:
        add_risk("Quality", "Outcome language needs a test", f"Subjective or unmeasured wording: {', '.join(vague_terms)}.", "low", 32, vague_evidence, "Convert each term into a measurable threshold and a named acceptance test.")

    high_risks = [r for r in risks if r.severity == "high"]
    medium_risks = [r for r in risks if r.severity == "medium"]
    blockers = [f"{r.category}: {r.title}" for r in high_risks]
    if not budget_present:
        blockers.append("Commercial: budget approval is missing")
    if not timeline_present:
        blockers.append("Delivery: target timeline is missing")
    blockers = list(dict.fromkeys(blockers))
    scores = [r.score for r in risks]
    risk_score = risk_score_calc(scores)["score"]
    scope_penalty = min(25, round(max(0.0, (density or 0) - 0.75) * 20))
    feasibility = max(0, min(100, round(92 - max(0, work_units - 8) * 2 - scope_penalty - len(high_risks) * 8 - len(medium_risks) * 2 - (0 if budget_present else 9) - (0 if timeline_present else 8))))

    # ---- clarifications (specific, one per distinct gap)
    clarifications: list[Clarification] = []

    def add_question(question: str, reason: str, category: str, evidence: str | None = None) -> None:
        if any(c.question == question for c in clarifications):
            return
        clarifications.append(Clarification(id=_id("q", question), question=question, reason=reason, category=category, evidence=evidence))

    if not budget_present:
        add_question("What budget range is approved, and which external or compliance costs must it include?", "A budget boundary is required to test commercial feasibility.", "Commercial")
    elif budget_verified and not budget_alloc_evidence:
        add_question(f"Does the {budget_summary} budget include third-party, compliance and hosting costs and a contingency, and how is it split across phases?", "The amount is stated, but what it covers is not.", "Commercial", budget_evidence)
    elif not budget_verified:
        add_question(f"Please confirm in writing that the budget is {budget_summary}.", "This figure was entered by the reviewer and is not in the client's message.", "Commercial")
    if not timeline_present:
        add_question("What is the target launch date, and which dates cannot move?", "A delivery window is required to identify the critical path.", "Delivery")
    elif not timeline_verified:
        add_question(f"Please confirm in writing that the delivery window is {timeline_summary}.", "This figure was entered by the reviewer and is not in the client's message.", "Delivery")
    elif urgent and not scope_priority_evidence:
        add_question(f"Which features can be deferred if the {timeline_summary} window cannot hold?", "The window is very short, so scope trade-offs must be agreed up front.", "Delivery", timeline_evidence)
    if timeline_present and not milestone_evidence:
        add_question(f"What are the key milestones and dependency dates inside the {timeline_summary} window?", "A delivery window needs milestones and dependency dates to check the critical path.", "Delivery", timeline_evidence)
    elif timeline_present and urgent:
        add_question("Are the stated milestone dates fixed, and who approves a scope change if one slips?", "The window is very short, so slippage needs a decision owner.", "Delivery", milestone_evidence)
    if compliance_evidence and not compliance_resolved:
        what = ", ".join(_standards(raw_brief)) or "security"
        parts = []
        if not controls_evidence:
            parts.append(f"which {what} controls apply to this release")
        if not owner_evidence:
            parts.append("who is the accountable compliance owner")
        parts.append("what evidence is needed for acceptance")
        add_question(("Please state " if len(parts) == 1 else "Please state ") + ", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + parts[-1] + ".", "A named compliance or security concern is still missing details.", "Compliance", compliance_evidence)
    if dependency_evidence and not (integ_owner_evidence and integ_access_evidence):
        ask = []
        if not integ_owner_evidence:
            ask.append(f"Who owns {target}")
        if not integ_access_evidence:
            ask.append("when will sandbox credentials and test data be available")
        add_question((", and ".join(ask) if len(ask) > 1 else ask[0])[0].upper() + (", and ".join(ask) if len(ask) > 1 else ask[0])[1:] + "?", "Integration access is a delivery dependency.", "Integration", dependency_evidence)
    for term in vague_terms[:3]:
        add_question(VAGUE_HINTS[term], f"\"{term}\" is stated without a measurable threshold.", "Quality", next((s for s in sentences if re.search(rf"(?<![\w-]){re.escape(term)}(?![\w-])", s, re.I)), None))
    for first, second in conflicts[:1]:
        add_question(f"Your brief says both \"{first.text}\" and \"{second.text}\". Which one is correct?", "Two statements appear to contradict each other.", "Scope", first.evidence)
    if feature_count + screen_count > 8 and not scope_priority_evidence:
        add_question("Which requirements are launch-critical, and what is explicitly out of scope for this release?", "Requirement density makes phase boundaries necessary for a credible estimate.", "Scope", requirements[0].evidence)
    if density is not None and density > 1.0 and not scope_priority_evidence:
        add_question(f"Which of the {feature_count} features and {screen_count} screens must ship in the first {timeline_summary}?", "The named scope looks larger than the stated window.", "Scope", timeline_evidence)

    approval = "blocked" if blockers else "conditional" if (medium_risks or clarifications) else "ready"  # ready only when nothing is blocked, risky, or still unanswered
    deliverables = [Deliverable(id=_id("del", r.text), name=r.text, evidence=r.evidence, status="verified") for r in requirements if r.requirement_type in ("feature", "screen")][:12]
    dependencies: list[Dependency] = []
    if dependency_evidence:
        dependencies.append(Dependency(id=_id("dep", target), name=f"Access to {target}", reason="Named in the client brief; access, ownership, and test data need confirmation.", evidence=dependency_evidence))
    if compliance_evidence:
        dependencies.append(Dependency(id=_id("dep", "compliance"), name="Compliance/security review", reason="The named standard or security requirement requires an accountable reviewer.", evidence=compliance_evidence))

    evidence_by_section = {
        "overview": sentences[:3], "outcomes": [s for s in sentences if _has(s, ("metric", "success", "accept", "%", "seconds", "rate"))],
        "deliverables": [r.evidence for r in requirements if r.requirement_type in ("feature", "screen") or r.category == "Scope"],
        "timeline": [x for x in [timeline_evidence, milestone_evidence, integ_access_evidence] if x], "budget": [budget_evidence] if budget_evidence else [],
        "brand": [s for s in sentences if _has(s, ("design", "brand", "visual", "content", "tone"))], "benchmarks": [s for s in sentences if _has(s, ("competitor", "reference", "like", "inspir"))],
        "technical": [s for s in sentences if _has(s, ("integrat", "api", "security", "hipaa", "gdpr", "pci", "coppa", "hosting", "cloud"))],
        "governance": [s for s in sentences if _has(s, ("approve", "owner", "stakeholder", "review", "sign-off", "communication"))], "criteria": [],
    }
    # ---- plain-language section content (every line is either quoted from the brief or an explicit "not stated")
    low_risks = [r for r in risks if r.severity == "low"]
    avg_risk = round(sum(scores) / len(scores)) if scores else 0
    risk_basis = risk_basis_text(scores, risk_score)
    build_items = [r for r in requirements if r.requirement_type in ("feature", "screen")]
    arch_checks = [("hosting or cloud provider", r"\bhosting\b|\bcloud\b|\baws\b|\bazure\b|\bgcp\b|\bon-?prem"), ("authentication method", r"\bauthenticat|\bsso\b|\bmfa\b|\boauth\b|\blogin\b"), ("data storage and residency", r"\bdatabase\b|\bdata residency\b|\bstorage\b|\bregion\b"), ("environments (staging, production)", r"\bstaging\b|\bproduction\b|\benvironments?\b"), ("monitoring and alerting", r"\bmonitoring\b|\balerting\b|\bobservability\b")]
    arch_missing = [name for name, pattern in arch_checks if not re.search(pattern, raw_brief, re.I)]
    security_verified = [f"{r.text}" for r in requirements if r.category == "Compliance"]
    bullet = lambda items: "\n".join(f"• {i}" for i in items)
    scope_reqs = [r for r in requirements if r.category == "Scope"]
    later_reqs = [r for r in scope_reqs if re.search(DEFERRED_RE, r.text, re.I)]
    phase_reqs = [r for r in scope_reqs if r not in later_reqs]
    milestone_sentences = [s for s in sentences if re.search(r"\bmilestones?\b", s, re.I) or len(re.findall(r"\bweeks?\s*\d+\b", s, re.I)) >= 2]
    milestone_items = [(w, label) for s in milestone_sentences for w, label in _milestones(s)]
    if build_items or phase_reqs or later_reqs:
        deliverables_text = "In scope (stated in the brief):\n" + bullet([r.text for r in phase_reqs] + [f"{'Screen' if r.requirement_type == 'screen' else 'Feature'}: {r.text}" for r in build_items])
        deliverables_text += ("\n\nLater phase / deferred (stated in the brief):\n" + bullet([r.text for r in later_reqs])) if later_reqs else "\n\nOut of scope: not stated in the brief. Confirm before treating anything else as excluded."
    else:
        deliverables_text = "No features, screens or scope statements were named in the brief."
    if milestone_items:
        last_week = max(w for w, _ in milestone_items)
        fit = "" if weeks is None else (f"\nLast milestone is week {last_week}; the window is {weeks:g} weeks ({'inside the window' if last_week <= weeks else 'EXCEEDS the window'}).")
        milestone_text = "\n" + bullet([f"Week {w}: {label}" for w, label in sorted(milestone_items)]) + fit
    else:
        milestone_text = " stated by the client (see evidence)." if milestone_evidence else " MISSING. The brief gives no milestones or dependency dates; confirm them before committing."
    access_line = f"\nDependency date: {integ_access_evidence}" if integ_access_evidence else ""
    custom: dict[str, str] = {
        "deliverables": deliverables_text,
        "timeline": (f"Target window: {timeline_summary} ({'stated in the brief' if timeline_verified else 'entered by the reviewer, not in the client words'}).\nMilestones:" + milestone_text + access_line) if timeline_present else "No delivery window is stated. Milestones: MISSING.",
        "budget": (f"Budget: {budget_summary} ({'stated in the brief' if budget_verified else 'entered by the reviewer, not in the client words'}).\nWhat it covers: " + ("stated by the client (see evidence)." if budget_alloc_evidence else "NOT STATED. Confirm whether it includes third-party, compliance and hosting costs and a contingency.")) if budget_present else "No budget is stated by the client.",
        "technical": ("Verified in the brief:\n" + (bullet(security_verified[:5]) if security_verified else "• No security or compliance requirement is stated.") + "\n\nNot stated in the brief (architecture details to confirm):\n" + (bullet(arch_missing) if arch_missing else "• Nothing from the standard checklist is missing.")),
        "criteria": (f"Feasibility {feasibility}/100. {risk_basis}\n{len(high_risks)} high and {len(medium_risks)} medium risks are counted as open risks. {len(low_risks)} low risk(s) are listed in the matrix and included in the average, but they are not counted as open risks and never create approval blockers.\nApproval readiness: {approval} (blocked = an unresolved high risk or a missing budget/timeline; conditional = medium risks or open questions; ready = none). This is an analysis result, not a stakeholder decision."),
    }
    sections: list[BriefSection] = []
    for position, (section_id, section_title, description) in enumerate(SECTION_DEFS, 1):
        evidence = list(dict.fromkeys(evidence_by_section.get(section_id, [])))
        if section_id in custom:
            content = custom[section_id]
        elif evidence:
            content = "Verified source signals are available below; no additional claims are inferred."
        else:
            content = "Not stated in the client brief. Confirm this area before treating it as committed scope."
        sections.append(BriefSection(id=section_id, index=position, title=section_title, description=description, content=content, evidence=evidence[:8]))

    verified = sum(1 for r in requirements if _norm(r.evidence) in normalized_raw)
    metrics = BriefMetrics(requirements_count=len(requirements), feature_count=feature_count, screen_count=screen_count, constraint_count=constraint_count, verified_evidence_count=verified, clarification_count=len(clarifications), high_risk_count=len(high_risks), medium_risk_count=len(medium_risks))
    analysis = BriefAnalysis(id=review_id or f"analysis_{hashlib.sha1((raw_brief + datetime.now(timezone.utc).isoformat()).encode()).hexdigest()[:10]}", title=title or f"{inferred_domain} project brief review", domain=inferred_domain, raw_brief=raw_brief, created_at=datetime.now(timezone.utc), requirements=requirements, risks=risks, clarifications=clarifications, deliverables=deliverables, dependencies=dependencies, sections=sections, metrics=metrics, feasibility_score=feasibility, risk_score=risk_score, approval_status=approval, blockers=blockers, budget_summary=budget_summary, timeline_summary=timeline_summary, budget_present=budget_present, timeline_present=timeline_present, budget_verified=budget_verified, timeline_verified=timeline_verified, risk_score_basis=risk_basis)
    analysis.content_hash = content_hash(analysis)
    return analysis
