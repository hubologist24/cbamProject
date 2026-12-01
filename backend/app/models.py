"""PostgreSQL schema - single source of truth."""
from datetime import date, datetime, timezone

from sqlalchemy import (
    BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow():
    return datetime.now(timezone.utc)


class Importer(Base):
    __tablename__ = "importers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    eori: Mapped[str] = mapped_column(String(40))
    country: Mapped[str] = mapped_column(String(2))
    city: Mapped[str] = mapped_column(String(100))
    address: Mapped[str] = mapped_column(String(300), default="")
    declarant_status: Mapped[str] = mapped_column(String(60), default="application_submitted")
    declarant_ref: Mapped[str | None] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    importer_id: Mapped[int] = mapped_column(ForeignKey("importers.id"))
    email: Mapped[str] = mapped_column(String(200), unique=True)
    full_name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20))  # admin | analyst | viewer
    password_hash: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Supplier(Base):
    __tablename__ = "suppliers"
    id: Mapped[int] = mapped_column(primary_key=True)
    importer_id: Mapped[int] = mapped_column(ForeignKey("importers.id"))
    name: Mapped[str] = mapped_column(String(200))
    country: Mapped[str] = mapped_column(String(2))
    contact_name: Mapped[str] = mapped_column(String(200))
    contact_email: Mapped[str] = mapped_column(String(200))
    language: Mapped[str] = mapped_column(String(10), default="en")
    portal_token: Mapped[str] = mapped_column(String(64), unique=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    installations = relationship("Installation", back_populates="supplier")


class Installation(Base):
    __tablename__ = "installations"
    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"))
    name: Mapped[str] = mapped_column(String(200))
    country: Mapped[str] = mapped_column(String(2))
    city: Mapped[str] = mapped_column(String(100))
    installation_code: Mapped[str] = mapped_column(String(60))  # operator/registry identifier
    production_route: Mapped[str] = mapped_column(String(100), default="")
    supplier = relationship("Supplier", back_populates="installations")


class Good(Base):
    """One customs-level import line: CN code x installation x period x quantity."""
    __tablename__ = "goods"
    id: Mapped[int] = mapped_column(primary_key=True)
    importer_id: Mapped[int] = mapped_column(ForeignKey("importers.id"))
    installation_id: Mapped[int] = mapped_column(ForeignKey("installations.id"))
    cn_code: Mapped[str] = mapped_column(String(12))
    description: Mapped[str] = mapped_column(String(300))
    period: Mapped[str] = mapped_column(String(10))  # '2026-Q2'
    quantity_t: Mapped[float] = mapped_column(Numeric(14, 3))
    origin_country: Mapped[str] = mapped_column(String(2))
    customs_ref: Mapped[str] = mapped_column(String(60), default="")


class EmissionsSubmission(Base):
    __tablename__ = "emissions_submissions"
    id: Mapped[int] = mapped_column(primary_key=True)
    installation_id: Mapped[int] = mapped_column(ForeignKey("installations.id"))
    cn_code: Mapped[str] = mapped_column(String(12))
    period: Mapped[str] = mapped_column(String(10))  # quarter or reporting year
    direct_see: Mapped[float | None] = mapped_column(Numeric(12, 5))
    indirect_see: Mapped[float | None] = mapped_column(Numeric(12, 5))
    precursors: Mapped[list] = mapped_column(JSONB, default=list)
    third_party_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    verifier_name: Mapped[str | None] = mapped_column(String(200))
    verification_ref: Mapped[str | None] = mapped_column(String(100))
    carbon_price_paid_eur_per_tco2e: Mapped[float] = mapped_column(Numeric(10, 2), default=0)
    status: Mapped[str] = mapped_column(String(20), default="pending_review")  # pending_review|approved|rejected
    source: Mapped[str] = mapped_column(String(40))  # seed | email_extraction | supplier_portal | manual
    source_task_id: Mapped[int | None] = mapped_column(ForeignKey("agent_tasks.id"))
    extraction_confidence: Mapped[float | None] = mapped_column(Float)
    field_confidence: Mapped[dict] = mapped_column(JSONB, default=dict)
    raw_excerpt: Mapped[str] = mapped_column(Text, default="")
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EmissionFactor(Base):
    """Default values (per CN prefix, optionally per country of origin)."""
    __tablename__ = "emission_factors"
    id: Mapped[int] = mapped_column(primary_key=True)
    cn_code: Mapped[str] = mapped_column(String(12))
    country: Mapped[str | None] = mapped_column(String(2))
    direct_see: Mapped[float] = mapped_column(Numeric(12, 5))
    indirect_see: Mapped[float] = mapped_column(Numeric(12, 5))
    version: Mapped[str] = mapped_column(String(30))
    source: Mapped[str] = mapped_column(String(200))


class RegulatoryRule(Base):
    """Versioned, effective-dated rules. Never updated in place: a change = a new version row."""
    __tablename__ = "regulatory_rules"
    __table_args__ = (UniqueConstraint("rule_key", "version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    rule_key: Mapped[str] = mapped_column(String(80))
    version: Mapped[str] = mapped_column(String(30))
    effective_from: Mapped[date] = mapped_column(Date)
    value: Mapped[dict] = mapped_column(JSONB)
    description: Mapped[str] = mapped_column(Text, default="")
    legal_ref: Mapped[str] = mapped_column(String(300), default="")
    verify_note: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(200), default="seed")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CertificateSimulation(Base):
    __tablename__ = "certificate_simulations"
    id: Mapped[int] = mapped_column(primary_key=True)
    importer_id: Mapped[int] = mapped_column(ForeignKey("importers.id"))
    created_by: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    price_series_label: Mapped[str] = mapped_column(String(100))
    inputs: Mapped[dict] = mapped_column(JSONB)
    results: Mapped[dict] = mapped_column(JSONB)


class AgentTask(Base):
    """Every agent proposal/action. Status machine per agent; human approval gates side effects."""
    __tablename__ = "agent_tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    agent: Mapped[str] = mapped_column(String(30))  # supplier_chaser | data_extractor | report_drafter
    task_type: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(30))
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"))
    period: Mapped[str | None] = mapped_column(String(60))
    title: Mapped[str] = mapped_column(String(300))
    escalation_level: Mapped[int] = mapped_column(Integer, default=0)
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    result: Mapped[dict] = mapped_column(JSONB, default=dict)
    llm_used: Mapped[bool] = mapped_column(Boolean, default=False)
    parent_task_id: Mapped[int | None] = mapped_column(ForeignKey("agent_tasks.id"))
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AuditLog(Base):
    """Append-only, hash-chained. UPDATE/DELETE/TRUNCATE blocked by DB trigger (see audit.py)."""
    __tablename__ = "audit_log"
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    ts: Mapped[str] = mapped_column(String(40))  # ISO-8601 UTC, hashed verbatim
    actor: Mapped[str] = mapped_column(String(200))
    action: Mapped[str] = mapped_column(String(80))
    entity_type: Mapped[str] = mapped_column(String(60))
    entity_id: Mapped[str] = mapped_column(String(60))
    payload_json: Mapped[str] = mapped_column(Text)  # canonical JSON, hashed verbatim
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))
