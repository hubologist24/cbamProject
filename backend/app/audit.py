"""Immutable, hash-chained audit log.

hash_n = sha256( prev_hash || canonical_json({seq, ts, actor, action, entity_type, entity_id, payload}) )

Append-only is enforced twice: (1) the application never issues UPDATE/DELETE, (2) a PostgreSQL
trigger raises on UPDATE, DELETE or TRUNCATE. Appends serialise on a transaction-scoped advisory
lock so the chain can never fork.
"""
import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .calc.engine import _jsonable
from .models import AuditLog

GENESIS = "0" * 64
_LOCK_ID = 774_211  # arbitrary advisory-lock id for the audit chain

TRIGGER_DDL = """
CREATE OR REPLACE FUNCTION audit_log_immutable() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'audit_log is append-only (attempted %)', TG_OP;
END; $$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS audit_log_no_mutation ON audit_log;
CREATE TRIGGER audit_log_no_mutation BEFORE UPDATE OR DELETE ON audit_log
  FOR EACH ROW EXECUTE FUNCTION audit_log_immutable();
DROP TRIGGER IF EXISTS audit_log_no_truncate ON audit_log;
CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log
  FOR EACH STATEMENT EXECUTE FUNCTION audit_log_immutable();
"""


def canonical(obj) -> str:
    return json.dumps(_jsonable(obj), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_hash(prev_hash: str, seq: int, ts: str, actor: str, action: str, entity_type: str,
                 entity_id: str, payload_json: str) -> str:
    body = canonical({"seq": seq, "ts": ts, "actor": actor, "action": action, "entity_type": entity_type,
                      "entity_id": entity_id, "payload": payload_json})
    return hashlib.sha256((prev_hash + body).encode("utf-8")).hexdigest()


def append(db: Session, actor: str, action: str, entity_type: str, entity_id, payload: dict,
           ts: datetime | None = None) -> AuditLog:
    """Append one entry inside the caller's transaction (commit is the caller's job)."""
    db.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": _LOCK_ID})
    last = db.execute(select(AuditLog).order_by(AuditLog.seq.desc()).limit(1)).scalar_one_or_none()
    seq = (last.seq + 1) if last else 1
    prev = last.hash if last else GENESIS
    ts_s = (ts or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="microseconds")
    payload_json = canonical(payload)
    h = compute_hash(prev, seq, ts_s, actor, action, entity_type, str(entity_id), payload_json)
    row = AuditLog(seq=seq, ts=ts_s, actor=actor, action=action, entity_type=entity_type,
                   entity_id=str(entity_id), payload_json=payload_json, prev_hash=prev, hash=h)
    db.add(row)
    db.flush()
    return row


def verify_chain(db: Session) -> dict:
    """Recompute every hash from stored content. Any edit anywhere breaks every later link."""
    rows = db.execute(select(AuditLog).order_by(AuditLog.seq)).scalars()
    prev, n, first_bad = GENESIS, 0, None
    expected_seq = 1
    for r in rows:
        n += 1
        recomputed = compute_hash(prev, r.seq, r.ts, r.actor, r.action, r.entity_type, r.entity_id, r.payload_json)
        if r.seq != expected_seq or r.prev_hash != prev or recomputed != r.hash:
            first_bad = {"seq": r.seq, "stored_hash": r.hash, "recomputed_hash": recomputed,
                         "stored_prev_hash": r.prev_hash, "expected_prev_hash": prev}
            break
        prev = r.hash
        expected_seq += 1
    return {"valid": first_bad is None, "entries_checked": n, "head_hash": prev if first_bad is None else None,
            "first_invalid": first_bad, "verified_at": datetime.now(timezone.utc).isoformat()}
