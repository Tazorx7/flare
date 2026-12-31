from __future__ import annotations

import copy
import logging
import uuid
from datetime import UTC, datetime, timedelta

from geoalchemy2.elements import WKTElement
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.intelligence import (
    MODEL_VERSION,
    compute_relations,
    embed,
    incident_embedding_text,
    related_for,
)
from app.models import CallSession, Incident, ReviewAction
from app.schemas import CATEGORY_LABELS, DECISION_TO_STATUS, IncidentFields
from app.security import hash_caller

logger = logging.getLogger("flare.services")

MAX_TRANSCRIPT_TURNS = 100
MAX_TURN_CHARS = 4000


def utcnow() -> datetime:
    return datetime.now(UTC)


def iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def default_state() -> dict:
    return {
        "status": "collecting",
        "fields": {},
        "proposal": None,
        "turn": 0,
        "asked_field": None,
        "skipped_fields": [],
        "saved_reference": None,
    }


# --- call sessions -----------------------------------------------------------------


def get_or_create_session(
    db: Session, call_sid: str, relay_session_id: str | None = None, from_number: str | None = None
) -> CallSession:
    session = db.scalar(select(CallSession).where(CallSession.twilio_call_sid == call_sid))
    if session is None:
        session = CallSession(
            twilio_call_sid=call_sid,
            relay_session_id=relay_session_id,
            caller_hash=hash_caller(from_number, settings.caller_hash_secret),
            state=default_state(),
            transcript=[],
        )
        db.add(session)
        db.commit()
        db.refresh(session)
    elif relay_session_id and session.relay_session_id != relay_session_id:
        session.relay_session_id = relay_session_id
        db.commit()
    return session


def append_turn(
    db: Session, session: CallSession, role: str, content: str, *, interrupted: bool = False
) -> None:
    transcript = list(session.transcript or [])
    entry = {"role": role, "text": (content or "")[:MAX_TURN_CHARS], "at": iso(utcnow())}
    if interrupted:
        entry["interrupted"] = True
    transcript.append(entry)
    session.transcript = transcript[-MAX_TRANSCRIPT_TURNS:]
    if role == "user":
        state = copy.deepcopy(session.state or default_state())
        state["turn"] = int(state.get("turn", 0)) + 1
        session.state = state
    db.commit()


def end_session(db: Session, call_sid: str) -> None:
    session = db.scalar(select(CallSession).where(CallSession.twilio_call_sid == call_sid))
    if session is not None and session.ended_at is None:
        session.ended_at = utcnow()
        db.commit()


# --- incidents ---------------------------------------------------------------------


def next_reference(db: Session) -> str:
    seq = db.execute(text("SELECT nextval('incident_reference_seq')")).scalar_one()
    return f"FL-{utcnow().year}-{int(seq):04d}"


def find_incident_by_idempotency_key(db: Session, key: str) -> Incident | None:
    return db.scalar(select(Incident).where(Incident.idempotency_key == key))


def create_incident(
    db: Session,
    data: IncidentFields,
    *,
    idempotency_key: str | None = None,
    missing_fields: list[str] | None = None,
    confidence: float | None = None,
    lat: float | None = None,
    lon: float | None = None,
) -> Incident:
    """Persist a PENDING_REVIEW incident. Commits before returning; relations are best effort."""
    if idempotency_key:
        existing = find_incident_by_idempotency_key(db, idempotency_key)
        if existing is not None:
            return existing

    description = (data.description or "").strip()
    location_text = (data.location_text or "").strip()
    category = data.category or "other"
    incident = Incident(
        reference=next_reference(db),
        category=category,
        description=description,
        location_text=location_text,
        observed_at=data.observed_at,
        impact_observed=(data.impact_observed or "").strip() or None,
        ongoing_status=data.ongoing_status or "unknown",
        evidence_available=data.evidence_available,
        follow_up_preference=data.follow_up_preference,
        status="PENDING_REVIEW",
        confidence=confidence,
        missing_fields=list(missing_fields or []),
        embedding=embed(incident_embedding_text(category, description, location_text)),
        embedding_model=MODEL_VERSION,
        idempotency_key=idempotency_key,
    )
    if lat is not None and lon is not None:
        incident.location = WKTElement(f"POINT({lon} {lat})", srid=4326)
    db.add(incident)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if idempotency_key:
            existing = find_incident_by_idempotency_key(db, idempotency_key)
            if existing is not None:
                return existing
        raise
    db.refresh(incident)
    try:
        compute_relations(db, incident, settings)
    except Exception:
        logger.exception("relation computation failed for %s", incident.reference)
        db.rollback()
    return incident


def serialize_incident(incident: Incident) -> dict:
    return {
        "id": str(incident.id),
        "reference": incident.reference,
        "category": incident.category,
        "category_label": CATEGORY_LABELS.get(incident.category, incident.category),
        "description": incident.description,
        "location_text": incident.location_text,
        "observed_at": iso(incident.observed_at),
        "impact_observed": incident.impact_observed,
        "ongoing_status": incident.ongoing_status,
        "evidence_available": incident.evidence_available,
        "follow_up_preference": incident.follow_up_preference,
        "status": incident.status,
        "confidence": incident.confidence,
        "missing_fields": incident.missing_fields or [],
        "created_at": iso(incident.created_at),
        "updated_at": iso(incident.updated_at),
        "reviewed_by": incident.reviewed_by,
        "reviewed_at": iso(incident.reviewed_at),
        "review_note": incident.review_note,
    }


def get_incident(db: Session, incident_id: uuid.UUID) -> Incident | None:
    return db.get(Incident, incident_id)


def list_incidents(db: Session, status: str | None = None, limit: int = 200) -> list[Incident]:
    query = select(Incident).order_by(Incident.created_at.desc()).limit(limit)
    if status:
        query = query.where(Incident.status == status)
    return list(db.scalars(query).all())


def incident_detail(db: Session, incident: Incident) -> dict:
    data = serialize_incident(incident)
    session = db.scalar(
        select(CallSession)
        .where(CallSession.incident_id == incident.id)
        .order_by(CallSession.updated_at.desc())
    )
    data["transcript"] = list(session.transcript or []) if session else []
    actions = db.scalars(
        select(ReviewAction)
        .where(ReviewAction.incident_id == incident.id)
        .order_by(ReviewAction.created_at.asc())
    ).all()
    data["review_actions"] = [
        {
            "reviewer": action.reviewer,
            "decision": action.decision,
            "note": action.note,
            "created_at": iso(action.created_at),
        }
        for action in actions
    ]
    return data


def related_incidents(db: Session, incident_id: uuid.UUID) -> list[dict]:
    results = []
    for item in related_for(db, incident_id):
        incident = item["incident"]
        results.append(
            {
                "id": str(incident.id),
                "reference": incident.reference,
                "category_label": CATEGORY_LABELS.get(incident.category, incident.category),
                "description": incident.description,
                "location_text": incident.location_text,
                "status": incident.status,
                "similarity": item["similarity"],
                "relation_type": item["relation_type"],
                "reviewed": item["reviewed"],
            }
        )
    return results


def review_incident(
    db: Session, incident: Incident, decision: str, reviewer: str, note: str | None
) -> Incident:
    incident.status = DECISION_TO_STATUS[decision]
    incident.reviewed_by = reviewer
    incident.reviewed_at = utcnow()
    incident.review_note = note
    db.add(
        ReviewAction(
            incident_id=incident.id, reviewer=reviewer, decision=decision, note=note
        )
    )
    db.commit()
    db.refresh(incident)
    return incident


def delete_incident(db: Session, incident: Incident) -> None:
    """Delete a report and its review trail; call sessions keep their own transcript."""
    db.execute(
        update(CallSession).where(CallSession.incident_id == incident.id).values(incident_id=None)
    )
    db.delete(incident)
    db.commit()


def purge_old_data(db: Session, days: int) -> dict[str, int]:
    """Delete call sessions and reports older than `days` (retention cleanup)."""
    if days < 1:
        raise ValueError("days must be >= 1")
    cutoff = utcnow() - timedelta(days=days)
    old_incidents = select(Incident.id).where(Incident.created_at < cutoff)
    db.execute(
        update(CallSession)
        .where(CallSession.incident_id.in_(old_incidents))
        .values(incident_id=None)
    )
    sessions_deleted = db.execute(
        delete(CallSession).where(CallSession.started_at < cutoff)
    ).rowcount or 0
    incidents_deleted = db.execute(delete(Incident).where(Incident.created_at < cutoff)).rowcount or 0
    db.commit()
    return {"call_sessions": sessions_deleted, "incidents": incidents_deleted}
