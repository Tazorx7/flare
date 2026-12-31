"""Reviewer API: list, inspect, review and related reports."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.api.auth import require_reviewer
from app.db import get_db
from app.schemas import IncidentCreate, IncidentFields, ReviewUpdate
from app.services import (
    create_incident,
    delete_incident,
    get_incident,
    incident_detail,
    list_incidents,
    related_incidents,
    review_incident,
    serialize_incident,
)

router = APIRouter(prefix="/api/incidents", dependencies=[Depends(require_reviewer)])


@router.get("")
def list_route(status: str | None = None, db: Session = Depends(get_db)) -> dict:
    return {"incidents": [serialize_incident(item) for item in list_incidents(db, status=status)]}


@router.post("", status_code=201)
def create_route(payload: IncidentCreate, db: Session = Depends(get_db)) -> dict:
    fields = IncidentFields(**payload.model_dump(exclude={"lat", "lon"}))
    incident = create_incident(db, fields, lat=payload.lat, lon=payload.lon)
    return incident_detail(db, incident)


@router.get("/{incident_id}")
def detail_route(incident_id: uuid.UUID, db: Session = Depends(get_db)) -> dict:
    incident = get_incident(db, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return incident_detail(db, incident)


@router.patch("/{incident_id}/review")
def review_route(
    incident_id: uuid.UUID,
    payload: ReviewUpdate,
    db: Session = Depends(get_db),
    reviewer: str = Depends(require_reviewer),
) -> dict:
    incident = get_incident(db, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    updated = review_incident(db, incident, payload.decision, reviewer, payload.note)
    return incident_detail(db, updated)


@router.delete("/{incident_id}", status_code=204)
def delete_route(incident_id: uuid.UUID, db: Session = Depends(get_db)) -> Response:
    incident = get_incident(db, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    delete_incident(db, incident)
    return Response(status_code=204)


@router.get("/{incident_id}/related")
def related_route(incident_id: uuid.UUID, db: Session = Depends(get_db)) -> dict:
    if get_incident(db, incident_id) is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return {"related": related_incidents(db, incident_id)}
