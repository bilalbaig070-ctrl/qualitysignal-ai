"""Tenant-scoped persistence. SQLite is for class/demo use; PostgreSQL is recommended for hosted pilots."""
from __future__ import annotations
import os
import re
import secrets
import time
import uuid
from datetime import datetime, timezone, date
from typing import Any

import pandas as pd
from sqlalchemy import (Boolean, DateTime, ForeignKey, Integer, String, Text, create_engine,
                        select, update, delete, func)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from security import hash_password, verify_password


class Base(DeclarativeBase):
    pass


class Company(Base):
    __tablename__ = "companies"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(140), nullable=False)
    slug: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    portal_key: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(300), nullable=False)
    role: Mapped[str] = mapped_column(String(30), default="owner", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class Complaint(Base):
    __tablename__ = "complaints"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), index=True, nullable=False)
    product: Mapped[str] = mapped_column(String(140), nullable=False)
    model: Mapped[str] = mapped_column(String(140), default="", nullable=False)
    software_version: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    title: Mapped[str] = mapped_column(String(220), nullable=False)
    complaint: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(60), nullable=False)
    priority: Mapped[str] = mapped_column(String(30), nullable=False)
    frequency: Mapped[str] = mapped_column(String(30), default="Not provided", nullable=False)
    confidence: Mapped[float] = mapped_column(nullable=False, default=0.0)
    status: Mapped[str] = mapped_column(String(30), default="New", nullable=False)
    reported_date: Mapped[str] = mapped_column(String(10), default="", nullable=False)
    source_type: Mapped[str] = mapped_column(String(40), nullable=False)
    source_label: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    rights_status: Mapped[str] = mapped_column(String(80), nullable=False)
    consent_recorded: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)



class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), index=True, nullable=False)
    actor_user_id: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    details: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)


class LoginThrottle(Base):
    __tablename__ = "login_throttle"
    email: Mapped[str] = mapped_column(String(254), primary_key=True)
    fails: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    blocked_until: Mapped[float] = mapped_column(default=0.0, nullable=False)


_ENGINE: Engine | None = None
_SESSION = None
_URL = ""


def database_url() -> str:
    url = os.getenv("QS_DATABASE_URL", "sqlite:///qualitysignal.db").strip()
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://") and "+psycopg" not in url:
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


def get_engine() -> Engine:
    global _ENGINE, _SESSION, _URL
    url = database_url()
    if _ENGINE is None or _URL != url:
        kwargs: dict[str, Any] = {"pool_pre_ping": True}
        if url.startswith("sqlite:"):
            kwargs["connect_args"] = {"check_same_thread": False}
        _ENGINE = create_engine(url, **kwargs)
        _SESSION = sessionmaker(bind=_ENGINE, expire_on_commit=False)
        _URL = url
    return _ENGINE


def session_factory():
    get_engine()
    return _SESSION


def init_db() -> None:
    engine = get_engine()
    Base.metadata.create_all(engine)
    # Backward-compatible additive migration for databases created by an earlier pilot build.
    if engine.dialect.name == "sqlite":
        from sqlalchemy import inspect, text
        columns = {c["name"] for c in inspect(engine).get_columns("complaints")}
        with engine.begin() as conn:
            if "reported_date" not in columns:
                conn.execute(text("ALTER TABLE complaints ADD COLUMN reported_date VARCHAR(10) NOT NULL DEFAULT ''"))
            if "frequency" not in columns:
                conn.execute(text("ALTER TABLE complaints ADD COLUMN frequency VARCHAR(30) NOT NULL DEFAULT 'Not provided'"))


def _slug(value: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:36] or "company"
    return f"{base}-{secrets.token_hex(3)}"


def create_workspace(company_name: str, full_name: str, email: str, password: str) -> dict[str, str]:
    company_name = company_name.strip()[:140]
    full_name = full_name.strip()[:120]
    email = email.strip().lower()
    if len(company_name) < 2 or len(full_name) < 2:
        raise ValueError("Enter both company and full name.")
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise ValueError("Enter a valid email address.")
    if len(password) < 10:
        raise ValueError("Password must be at least 10 characters.")
    init_db()
    S = session_factory()
    with S() as s:
        if s.scalar(select(User).where(User.email == email)):
            raise ValueError("This email already has an account. Sign in.")
        company_id = uuid.uuid4().hex
        company = Company(id=company_id, name=company_name, slug=_slug(company_name), portal_key=secrets.token_urlsafe(28))
        user = User(id=uuid.uuid4().hex, company_id=company_id, full_name=full_name,
                    email=email, password_hash=hash_password(password), role="owner")
        s.add(company)
        s.flush()  # PostgreSQL needs the company row before rows that reference it
        s.add(user)
        s.flush()
        s.add(AuditEvent(id=uuid.uuid4().hex, company_id=company_id, actor_user_id=user.id, event_type="workspace_created", entity_id=company_id, details="Owner workspace created"))
        s.commit()
        return {"company_id": company.id, "company_name": company.name, "slug": company.slug,
                "portal_key": company.portal_key, "user_id": user.id, "full_name": user.full_name,
                "email": user.email, "role": user.role}


def authenticate(email: str, password: str) -> dict[str, str] | None:
    init_db()
    S = session_factory()
    with S() as s:
        key = email.strip().lower()[:254]
        throttle = s.get(LoginThrottle, key)
        if throttle and throttle.blocked_until > time.time():
            raise ValueError("Too many failed attempts. Try again in 5 minutes.")
        user = s.scalar(select(User).where(User.email == key))
        if not user or not verify_password(password, user.password_hash):
            if not throttle:
                throttle = LoginThrottle(email=key, fails=0, blocked_until=0.0)
                s.add(throttle)
            throttle.fails += 1
            if throttle.fails >= 5:
                throttle.fails, throttle.blocked_until = 0, time.time() + 300
            s.commit()
            return None
        if throttle:
            s.delete(throttle)
        company = s.get(Company, user.company_id)
        if not company:
            return None
        s.add(AuditEvent(id=uuid.uuid4().hex, company_id=user.company_id, actor_user_id=user.id, event_type="user_login", entity_id=user.id, details="Successful login"))
        s.commit()
        return {"company_id": user.company_id, "company_name": company.name, "slug": company.slug,
                "portal_key": company.portal_key, "user_id": user.id, "full_name": user.full_name,
                "email": user.email, "role": user.role}


def add_team_member(company_id: str, full_name: str, email: str, password: str, role: str = "analyst", actor_user_id: str = "") -> None:
    if role not in {"admin", "analyst", "viewer"}:
        raise ValueError("Invalid role.")
    if len(full_name.strip()) < 2 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email.strip()):
        raise ValueError("Enter a valid name and email.")
    S = session_factory()
    with S() as s:
        if s.scalar(select(User).where(User.email == email.strip().lower())):
            raise ValueError("This email is already registered.")
        new_user_id = uuid.uuid4().hex
        s.add(User(id=new_user_id, company_id=company_id, full_name=full_name.strip(),
                   email=email.strip().lower(), password_hash=hash_password(password), role=role))
        s.add(AuditEvent(id=uuid.uuid4().hex, company_id=company_id, actor_user_id=actor_user_id, event_type="team_member_created", entity_id=new_user_id, details=f"Role: {role}"))
        s.commit()


def change_password(user_id: str, old: str, new: str) -> None:
    S = session_factory()
    with S() as s:
        user = s.get(User, user_id)
        if not user or not verify_password(old, user.password_hash):
            raise ValueError("Current password is incorrect.")
        user.password_hash = hash_password(new)
        s.add(AuditEvent(id=uuid.uuid4().hex, company_id=user.company_id, actor_user_id=user_id, event_type="password_changed", entity_id=user_id, details="Password changed"))
        s.commit()


def get_company_by_portal_key(portal_key: str) -> dict[str, str] | None:
    if not portal_key:
        return None
    S = session_factory()
    with S() as s:
        c = s.scalar(select(Company).where(Company.portal_key == portal_key.strip()))
        return {"id": c.id, "name": c.name, "slug": c.slug} if c else None


def rotate_portal_key(company_id: str, actor_user_id: str = "") -> str:
    new_key = secrets.token_urlsafe(28)
    S = session_factory()
    with S() as s:
        s.execute(update(Company).where(Company.id == company_id).values(portal_key=new_key))
        s.add(AuditEvent(id=uuid.uuid4().hex, company_id=company_id, actor_user_id=actor_user_id, event_type="portal_key_rotated", entity_id=company_id, details="Customer portal key rotated"))
        s.commit()
    return new_key


def create_complaint(company_id: str, record: dict[str, Any]) -> str:
    from core import categorize, suggest_priority, redact_text
    S = session_factory()
    category, confidence = categorize(record.get("complaint", ""))
    priority = suggest_priority(record.get("complaint", ""), record.get("frequency", "Sometimes"))
    complaint_id = "QS-" + uuid.uuid4().hex[:10].upper()
    clean = redact_text(record.get("complaint", ""))
    title = redact_text(record.get("title", "Product issue"))
    with S() as s:
        s.add(Complaint(id=complaint_id, company_id=company_id,
            product=redact_text(record.get("product", "")).strip()[:140], model=redact_text(record.get("model", "")).strip()[:140],
            software_version=redact_text(record.get("software_version", "")).strip()[:80], title=title[:220],
            complaint=clean[:5000], category=category, priority=priority, frequency=record.get("frequency", "Not provided"), confidence=confidence,
            source_type=record.get("source_type", "customer_portal"),
            source_label=record.get("source_label", "Customer portal")[:200],
            rights_status=record.get("rights_status", "consent_recorded"),
            consent_recorded=bool(record.get("consent_recorded", False)),
            reported_date=date.today().isoformat()))
        s.add(AuditEvent(id=uuid.uuid4().hex, company_id=company_id, actor_user_id="", event_type="customer_complaint_submitted", entity_id=complaint_id, details="Consent recorded"))
        s.commit()
    return complaint_id


def import_complaints(company_id: str, frame: pd.DataFrame, source_label: str, source_type: str = "authorized_import", rights_status: str = "company_attested_not_independently_verified", actor_user_id: str = "") -> int:
    from core import categorize, suggest_priority, redact_text, normalize_import
    clean = normalize_import(frame)
    S = session_factory()
    rows = []
    for row in clean.to_dict("records"):
        category, confidence = categorize(row["complaint"])
        rows.append(Complaint(id="QS-" + uuid.uuid4().hex[:10].upper(), company_id=company_id,
            product=redact_text(row["product"])[:140], model=redact_text(row.get("model", ""))[:140], software_version=redact_text(row.get("software_version", ""))[:80],
            title=redact_text(row.get("title") or "Imported complaint")[:220],
            complaint=redact_text(row["complaint"])[:5000], category=category,
            priority=suggest_priority(row["complaint"], "Not provided"), frequency="Not provided", confidence=confidence,
            source_type=source_type, source_label=source_label[:200],
            rights_status=rights_status, consent_recorded=True,
            reported_date=str(row.get("date") or date.today().isoformat())[:10]))
    with S() as s:
        s.add_all(rows)
        s.add(AuditEvent(id=uuid.uuid4().hex, company_id=company_id, actor_user_id=actor_user_id, event_type="complaints_imported", entity_id="", details=f"{len(rows)} rows; {source_label[:120]}"))
        s.commit()
    return len(rows)


def get_complaints(company_id: str) -> pd.DataFrame:
    init_db()
    S = session_factory()
    with S() as s:
        rows = s.scalars(select(Complaint).where(Complaint.company_id == company_id).order_by(Complaint.created_at.desc())).all()
        return pd.DataFrame([{
            "id": r.id, "date": r.reported_date or (r.created_at.date().isoformat() if r.created_at else ""),
            "product": r.product, "model": r.model, "software_version": r.software_version,
            "title": r.title, "complaint": r.complaint, "category": r.category,
            "priority": r.priority, "frequency": r.frequency, "confidence": round(float(r.confidence), 3),
            "status": r.status, "source_type": r.source_type, "source_label": r.source_label,
            "rights_status": r.rights_status
        } for r in rows])


def update_complaint_status(company_id: str, complaint_id: str, status: str, actor_user_id: str = "") -> bool:
    allowed = {"New", "Investigating", "Planned", "Resolved", "Closed"}
    if status not in allowed:
        raise ValueError("Invalid status")
    S = session_factory()
    with S() as s:
        result = s.execute(update(Complaint).where(Complaint.company_id == company_id, Complaint.id == complaint_id).values(status=status))
        if result.rowcount == 1:
            s.add(AuditEvent(id=uuid.uuid4().hex, company_id=company_id, actor_user_id=actor_user_id, event_type="complaint_status_updated", entity_id=complaint_id, details=f"Status: {status}"))
        s.commit()
        return result.rowcount == 1


def get_audit_events(company_id: str, limit: int = 100) -> pd.DataFrame:
    S = session_factory()
    with S() as s:
        rows = s.scalars(select(AuditEvent).where(AuditEvent.company_id == company_id).order_by(AuditEvent.created_at.desc()).limit(limit)).all()
        return pd.DataFrame([{"date": r.created_at.isoformat() if r.created_at else "", "event": r.event_type, "entity_id": r.entity_id, "details": r.details} for r in rows])


def company_count(company_id: str) -> int:
    S = session_factory()
    with S() as s:
        return int(s.scalar(select(func.count()).select_from(Complaint).where(Complaint.company_id == company_id)) or 0)


def delete_company_data(company_id: str) -> int:
    """Owner-only destructive action; caller must perform explicit confirmation."""
    S = session_factory()
    with S() as s:
        result = s.execute(delete(Complaint).where(Complaint.company_id == company_id))
        s.commit()
        return int(result.rowcount or 0)


class ArticleVote(Base):
    __tablename__ = "article_votes"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    article: Mapped[str] = mapped_column(String(40), index=True)
    up: Mapped[int] = mapped_column(Integer)


class Post(Base):
    __tablename__ = "posts"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    company_id: Mapped[str] = mapped_column(String(64), index=True)
    author: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(String(2000))
    created: Mapped[float] = mapped_column(index=True)


def vote_article(article: str, up: bool) -> None:
    with session_factory()() as s:
        s.add(ArticleVote(id=uuid.uuid4().hex, article=article, up=int(up)))
        s.commit()


def article_votes(article: str) -> tuple[int, int]:
    with session_factory()() as s:
        rows = s.scalars(select(ArticleVote.up).where(ArticleVote.article == article)).all()
        return sum(rows), len(rows) - sum(rows)


def add_post(company_id: str, author: str, body: str) -> None:
    body = body.strip()
    if not 3 <= len(body) <= 2000:
        raise ValueError("Write between 3 and 2,000 characters.")
    with session_factory()() as s:
        s.add(Post(id=uuid.uuid4().hex, company_id=company_id, author=author[:120], body=body, created=time.time()))
        s.commit()


def list_posts(company_id: str, limit: int, offset: int = 0) -> list[tuple[str, str, float]]:
    with session_factory()() as s:
        q = select(Post).where(Post.company_id == company_id).order_by(Post.created.desc()).limit(limit).offset(offset)
        return [(p.author, p.body, p.created) for p in s.scalars(q).all()]
