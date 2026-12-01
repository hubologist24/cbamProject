"""DATA-EXTRACTOR agent - parses supplier replies (XLSX/CSV/PDF/email text) into emissions_submissions rows.

Hard rule: extracted data is ALWAYS written with status='pending_review'. The calc engine ignores
anything not 'approved', so unverified data can never reach a calculation. Low-confidence fields are
highlighted for the reviewer. The LLM (if configured) is only a fallback for unstructured text, and
every LLM-proposed value must be quoted verbatim from the source (grounding check) or it is dropped.
"""
import base64
import csv
import difflib
import io
import json
import re
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, services
from ..llm import llm
from ..models import AgentTask, EmissionsSubmission, Installation, Supplier

AGENT = "data_extractor"

SYNONYMS = {
    "cn_code": ["cn code", "cn code of good", "product cn code", "goods cn code", "cn code of the good"],
    "period": ["reporting period", "period", "reporting year"],
    "direct_see": ["direct specific embedded emissions", "direct see", "see direct", "direct emissions tco2e t",
                   "specific direct embedded emissions"],
    "indirect_see": ["indirect specific embedded emissions", "indirect see", "see indirect",
                     "indirect emissions tco2e t", "specific indirect embedded emissions"],
    "precursor_cn": ["precursor cn code", "cn code of precursor"],
    "precursor_mass": ["precursor mass per tonne", "precursor consumption t t", "mass of precursor per tonne of good",
                       "precursor mass per tonne of good"],
    "precursor_direct": ["precursor direct see", "precursor direct specific embedded emissions"],
    "precursor_indirect": ["precursor indirect see", "precursor indirect specific embedded emissions"],
    "precursor_verified": ["precursor data verified", "precursor verified by accredited verifier"],
    "precursor_installation": ["precursor source installation", "precursor installation"],
    "verified": ["verified by accredited verifier", "third party verified", "verified"],
    "verifier": ["verifier", "verification body", "verifier name", "accredited verifier"],
    "verification_ref": ["verification statement no", "verification reference", "verification statement reference"],
    "carbon_price": ["carbon price paid eur tco2e", "carbon price paid", "carbon price effectively paid"],
}
NUMERIC = {"direct_see", "indirect_see", "precursor_mass", "precursor_direct", "precursor_indirect", "carbon_price"}
BOOLEAN = {"verified", "precursor_verified"}
REQUIRED = ["cn_code", "period", "direct_see"]


def _norm(s: str) -> str:
    s = s.lower()
    s = re.sub(r"\(.*?\)|\[.*?\]", " ", s)  # drop units like (tCO2e/t)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


_FLAT = [(_norm(v), k) for k, vs in SYNONYMS.items() for v in vs]


def match_label(label: str) -> tuple[str | None, float]:
    n = _norm(label)
    if not n:
        return None, 0.0
    for syn, key in _FLAT:
        if n == syn:
            return key, 0.97
    best = max(((difflib.SequenceMatcher(None, n, syn).ratio(), key) for syn, key in _FLAT), default=(0, None))
    if best[0] >= 0.82:
        return best[1], round(best[0] * 0.9, 2)
    return None, 0.0


def _coerce(key: str, raw) -> tuple[object, float]:
    """Returns (value, confidence multiplier)."""
    if raw is None or str(raw).strip() == "":
        return None, 0.0
    s = str(raw).strip()
    if key in NUMERIC:
        if isinstance(raw, (int, float)):
            return float(raw), 1.0
        m = re.search(r"-?\d+(?:[.,]\d+)?", s)
        if not m:
            return None, 0.0
        v = m.group(0)
        mult = 0.9 if "," in v else 1.0  # comma decimal: plausible but flag slightly
        return float(v.replace(",", ".")), mult
    if key in BOOLEAN:
        return s.lower() in {"yes", "y", "true", "ja", "так", "evet", "1", "x"}, 1.0
    if key in {"cn_code", "precursor_cn"}:
        digits = re.sub(r"\D", "", s)
        return (digits, 1.0) if len(digits) in (4, 6, 8) else (s, 0.5)
    return s, 1.0


def _put(fields, conf, prov, key, raw, base_conf, where):
    val, mult = _coerce(key, raw)
    if val is None:
        return
    c = round(base_conf * mult, 2)
    if key not in fields or c > conf[key]:
        fields[key], conf[key], prov[key] = val, c, where


def parse_rows(rows: list[tuple[str, object, str]]) -> tuple[dict, dict, dict]:
    """rows: (label, value, location)."""
    fields, conf, prov = {}, {}, {}
    for label, value, where in rows:
        key, c = match_label(str(label or ""))
        if key:
            _put(fields, conf, prov, key, value, c, where)
    return fields, conf, prov


def rows_from_xlsx(data: bytes) -> list[tuple]:
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    out = []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            cells = [c for c in row if c.value is not None]
            if len(cells) >= 2 and isinstance(cells[0].value, str):
                out.append((cells[0].value, cells[1].value, f"{ws.title}!{cells[1].coordinate}"))
    return out


def rows_from_csv(data: bytes) -> list[tuple]:
    text = data.decode("utf-8-sig", errors="replace")
    return [(r[0], r[1], f"csv:line{i + 1}") for i, r in enumerate(csv.reader(io.StringIO(text))) if len(r) >= 2]


def text_from_pdf(data: bytes) -> str:
    from pypdf import PdfReader
    return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages)


def rows_from_text(text: str, origin: str) -> list[tuple]:
    out = []
    for i, line in enumerate(text.splitlines()):
        m = re.match(r"\s*[-*•]?\s*([A-Za-z][^:]{2,80}?)\s*[:=]\s*(.+)$", line)
        if m:
            out.append((m.group(1), m.group(2), f"{origin}:line{i + 1}"))
    return out


FREE_TEXT_PATTERNS = [  # lower confidence: values found in prose
    ("verification_ref", re.compile(r"(?:statement|reference|ref\.?)\s*(?:no\.?|number|#)?\s*\(?\s*(?:ref\s+)?"
                                    r"([A-Z]{2,}[-/][A-Z0-9][A-Z0-9/-]+)")),
    ("period", re.compile(r"(?:calendar|reporting)\s+year\s+(20\d\d)", re.I)),
    ("verifier", re.compile(r"verified by\s+([A-Z][\w&.\- ]{3,60}?)(?:[,.;\n(]|$)")),
]


def free_text(text: str, origin: str, fields, conf, prov):
    for key, rx in FREE_TEXT_PATTERNS:
        if key in fields:
            continue
        m = rx.search(text)
        if m:
            _put(fields, conf, prov, key, m.group(1).strip(), 0.70, f"{origin}: \"{m.group(0).strip()[:80]}\"")


def llm_fallback(text: str, missing: list[str], fields, conf, prov) -> bool:
    if not llm.enabled or not missing or not text.strip():
        return False
    out = llm.chat(
        "Extract CBAM emissions fields from a supplier email. Return ONLY JSON: "
        '{"<field>": {"value": "...", "quote": "<exact substring of the text containing the value>"}}. '
        f"Fields: {', '.join(missing)}. Omit any field not explicitly stated. Never estimate.",
        text[:8000], temperature=0,
    )
    try:
        data = json.loads(out[out.index("{"): out.rindex("}") + 1]) if out else {}
    except Exception:
        return False
    used = False
    for k, v in data.items():
        if k in missing and isinstance(v, dict):
            quote, val = str(v.get("quote", "")), str(v.get("value", ""))
            if quote and quote in text and val and val.replace(",", ".") in quote.replace(",", "."):
                _put(fields, conf, prov, k, val, 0.60, f"LLM (grounded quote): \"{quote[:80]}\"")
                used = True
    return used


def extract(message: dict, expected_cn: list[str], low_threshold: float) -> dict:
    """Pure-ish extraction of one inbound message: body + attachments -> structured candidate."""
    fields, conf, prov = {}, {}, {}
    sources = []
    texts = [("email body", message.get("body", ""))]
    for att in message.get("attachments", []):
        name = att["filename"]
        data = base64.b64decode(att["content_b64"])
        lname = name.lower()
        if lname.endswith((".xlsx", ".xlsm")):
            f, c, p = parse_rows(rows_from_xlsx(data))
        elif lname.endswith(".csv"):
            f, c, p = parse_rows(rows_from_csv(data))
        elif lname.endswith(".pdf"):
            t = text_from_pdf(data)
            texts.append((name, t))
            f, c, p = parse_rows(rows_from_text(t, name))
        else:
            t = data.decode("utf-8", errors="replace")
            texts.append((name, t))
            f, c, p = parse_rows(rows_from_text(t, name))
        sources.append(name)
        for k in f:
            if k not in fields or c[k] > conf[k]:
                fields[k], conf[k], prov[k] = f[k], c[k], f"{name} [{p[k]}]"
    for origin, t in texts:
        f, c, p = parse_rows(rows_from_text(t, origin))
        for k in f:
            if k not in fields:
                fields[k], conf[k], prov[k] = f[k], round(c[k] * 0.95, 2), p[k]
        free_text(t, origin, fields, conf, prov)
    sources.insert(0, "email body")

    missing = [k for k in REQUIRED + ["indirect_see", "verifier", "verification_ref"] if k not in fields]
    llm_used = llm_fallback("\n\n".join(t for _, t in texts), missing, fields, conf, prov)

    warnings = []
    if "cn_code" in fields and expected_cn and not any(str(fields["cn_code"]).startswith(e[:4]) for e in expected_cn):
        warnings.append(f"CN code {fields['cn_code']} not among goods imported from this supplier")
        conf["cn_code"] = min(conf["cn_code"], 0.5)
    for k in ("direct_see", "indirect_see", "precursor_direct", "precursor_indirect"):
        if k in fields and not (0 <= fields[k] <= 50):
            warnings.append(f"{k}={fields[k]} outside plausible range 0-50 tCO2e/t")
            conf[k] = min(conf[k], 0.3)
    if "precursor_mass" in fields and not (0 < fields["precursor_mass"] <= 5):
        warnings.append(f"precursor_mass={fields['precursor_mass']} outside plausible range")
        conf["precursor_mass"] = min(conf["precursor_mass"], 0.3)
    for k in REQUIRED:
        if k not in fields:
            warnings.append(f"Required field '{k}' not found")
    overall = min([conf.get(k, 0.0) for k in REQUIRED] + [v for v in conf.values()]) if fields else 0.0
    low = sorted(k for k, v in conf.items() if v < low_threshold)
    return {"fields": fields, "field_confidence": conf, "provenance": prov, "overall_confidence": round(overall, 2),
            "low_confidence_fields": low, "warnings": warnings, "sources": sources, "llm_used": llm_used}


def _period_from(v) -> str:
    s = str(v)
    m = re.search(r"(20\d\d)\s*[-/ ]?\s*Q([1-4])", s, re.I)
    if m:
        return f"{m.group(1)}-Q{m.group(2)}"
    m = re.search(r"20\d\d", s)
    return m.group(0) if m else s


def process_inbound(db: Session, supplier: Supplier, message: dict, actor: str,
                    parent_task: AgentTask | None = None) -> AgentTask:
    rules = services.load_rules(db)
    thr = float(rules.get("agent.extraction_policy", date.today()).value["low_confidence_threshold"])
    insts = db.execute(select(Installation).where(Installation.supplier_id == supplier.id)).scalars().all()
    from ..models import Good
    expected_cn = sorted({g.cn_code for g in db.execute(select(Good).where(
        Good.installation_id.in_([i.id for i in insts]))).scalars()})

    task = AgentTask(agent=AGENT, task_type="extract_reply", status="running", supplier_id=supplier.id,
                     title=f"Extract emissions data from {supplier.name} reply", parent_task_id=parent_task.id
                     if parent_task else None,
                     payload={"message": {k: v for k, v in message.items() if k != "attachments"},
                              "attachments": [{"filename": a["filename"], "size": len(a["content_b64"]) * 3 // 4}
                                              for a in message.get("attachments", [])]})
    db.add(task)
    db.flush()
    ex = extract(message, expected_cn, thr)
    f = ex["fields"]
    sub = None
    if all(k in f for k in REQUIRED):
        cn = str(f["cn_code"])
        inst = next((i for i in insts if any(g.startswith(cn[:4]) for g in expected_cn)), insts[0] if insts else None)
        precursors = []
        if "precursor_cn" in f:
            precursors.append({
                "cn_code": f["precursor_cn"], "mass_per_t": f.get("precursor_mass"),
                "direct_see": f.get("precursor_direct"), "indirect_see": f.get("precursor_indirect"),
                "third_party_verified": bool(f.get("precursor_verified", f.get("verified", False))),
                "source_installation": f.get("precursor_installation"),
            })
        full_cn = next((g for g in expected_cn if g.startswith(cn)), cn)
        sub = EmissionsSubmission(
            installation_id=inst.id, cn_code=full_cn, period=_period_from(f["period"]),
            direct_see=f["direct_see"], indirect_see=f.get("indirect_see"), precursors=precursors,
            third_party_verified=bool(f.get("verified", False)), verifier_name=f.get("verifier"),
            verification_ref=f.get("verification_ref"), carbon_price_paid_eur_per_tco2e=f.get("carbon_price", 0),
            status="pending_review", source="email_extraction", source_task_id=task.id,
            extraction_confidence=ex["overall_confidence"], field_confidence=ex["field_confidence"],
            raw_excerpt=json.dumps(ex["provenance"], ensure_ascii=False, indent=1),
        )
        db.add(sub)
        db.flush()
    task.status = "awaiting_review" if sub else "failed_needs_manual_entry"
    task.llm_used = ex["llm_used"]
    task.result = {**ex, "submission_id": sub.id if sub else None,
                   "low_confidence_threshold": thr,
                   "note": "All extracted data requires human verification before use in calculations."}
    audit.append(db, f"agent:{AGENT}", "extraction.completed", "agent_task", task.id,
                 {"supplier_id": supplier.id, "submission_id": sub.id if sub else None,
                  "fields": ex["fields"], "field_confidence": ex["field_confidence"],
                  "overall_confidence": ex["overall_confidence"], "low_confidence_fields": ex["low_confidence_fields"],
                  "warnings": ex["warnings"], "llm_used": ex["llm_used"], "status": task.status})
    return task


def review(db: Session, sub: EmissionsSubmission, approve: bool, reviewer_id: int, reviewer: str,
           corrections: dict | None = None, note: str = "") -> EmissionsSubmission:
    before = {"direct_see": sub.direct_see, "indirect_see": sub.indirect_see, "precursors": sub.precursors,
              "third_party_verified": sub.third_party_verified, "verification_ref": sub.verification_ref}
    allowed = {"direct_see", "indirect_see", "third_party_verified", "verifier_name", "verification_ref", "period",
               "precursors"}
    for k, v in (corrections or {}).items():
        if k in allowed:
            setattr(sub, k, v)
    sub.status = "approved" if approve else "rejected"
    sub.reviewed_by, sub.reviewed_at, sub.review_note = reviewer_id, datetime.now(timezone.utc), note
    superseded = []
    if approve:
        for old in db.execute(select(EmissionsSubmission).where(
                EmissionsSubmission.installation_id == sub.installation_id,
                EmissionsSubmission.cn_code == sub.cn_code, EmissionsSubmission.period == sub.period,
                EmissionsSubmission.status == "approved", EmissionsSubmission.id != sub.id)).scalars():
            old.status = "superseded"
            superseded.append(old.id)
    if sub.source_task_id:
        t = db.get(AgentTask, sub.source_task_id)
        if t:
            t.status = "verified" if approve else "rejected"
            t.decided_by, t.decided_at = reviewer_id, datetime.now(timezone.utc)
    audit.append(db, reviewer, "submission.approved" if approve else "submission.rejected", "emissions_submission",
                 sub.id, {"before": before, "corrections": corrections or {}, "note": note,
                          "superseded_submission_ids": superseded,
                          "after": {"direct_see": sub.direct_see, "indirect_see": sub.indirect_see,
                                    "precursors": sub.precursors, "status": sub.status}})
    return sub
