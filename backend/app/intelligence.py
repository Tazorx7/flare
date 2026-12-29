"""Deterministic text embeddings and related-incident suggestions.

Adapted from EcoWatch's hashed-words-v1 idea (Apache-2.0, see NOTICE).
shortcut: lexical hashed bag-of-words, not a trained semantic model; swap in MiniLM
or an embeddings API before claiming semantic correlation.
Relations are ranking signals only: reports are never merged or auto-verified.
"""

from __future__ import annotations

import hashlib
import math
import re

from sqlalchemy import select
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Incident, IncidentRelation

DIM = 384
MODEL_VERSION = "hashed-words-v1"

_STOP = frozenset(
    ["a", "an", "and", "are", "as", "at", "be", "been", "being", "but", "by", "can", "could", "did", "do", "does", "for", "from", "had", "has", "have", "he", "her", "him", "his", "how", "i", "if", "in", "into", "is", "it", "its", "me", "my", "no", "not", "of", "on", "or", "our", "she", "so", "that", "the", "their", "them", "then", "there", "these", "they", "this", "those", "to", "too", "us", "was", "we", "were", "what", "when", "where", "which", "who", "will", "with", "would", "you", "your", "near", "around", "here"]
)
_WORD = re.compile(r"[a-z0-9]+")


def tokens(value: str | None) -> list[str]:
    return [w for w in _WORD.findall((value or "").lower()) if len(w) > 1 and w not in _STOP]


def embed(value: str | None) -> list[float] | None:
    terms = tokens(value)
    if not terms:
        return None
    values = [0.0] * DIM
    for term in terms:
        bucket = int.from_bytes(hashlib.sha256(term.encode()).digest()[:4], "big") % DIM
        values[bucket] += 1.0
    norm = math.sqrt(math.fsum(v * v for v in values))
    return [v / norm for v in values]


def cosine(a: list[float] | None, b: list[float] | None) -> float:
    if not a or not b:
        return 0.0
    return math.fsum(x * y for x, y in zip(a, b, strict=False))


def incident_embedding_text(category: str | None, description: str | None, location: str | None) -> str:
    return f"{category or ''} {description or ''} {location or ''}"


def _add_relation(
    db: Session, incident_id, other_id, similarity: float, relation_type: str
) -> bool:
    exists = db.scalar(
        select(IncidentRelation.id).where(
            IncidentRelation.incident_id == incident_id,
            IncidentRelation.related_incident_id == other_id,
            IncidentRelation.relation_type == relation_type,
        )
    )
    if exists:
        return False
    db.add(
        IncidentRelation(
            incident_id=incident_id,
            related_incident_id=other_id,
            similarity=round(float(similarity), 4),
            relation_type=relation_type,
        )
    )
    return True


def compute_relations(db: Session, incident: Incident, settings: Settings) -> int:
    """Store candidate relations for a new incident. Never merges or verifies."""
    others = db.scalars(select(Incident).where(Incident.id != incident.id)).all()
    created = 0
    for other in others:
        sim = (
            cosine(incident.embedding, other.embedding)
            if incident.embedding and other.embedding
            else 0.0
        )
        if incident.embedding and other.embedding and sim >= settings.related_similarity_threshold:
            created += int(_add_relation(db, incident.id, other.id, sim, "similar_text"))

    if incident.location is not None:
        nearby_ids = set(
            db.execute(
                sql_text(
                    "SELECT id FROM incidents WHERE id <> :id AND location IS NOT NULL "
                    "AND ST_DWithin(location, (SELECT location FROM incidents WHERE id = :id), :meters)"
                ),
                {"id": incident.id, "meters": settings.related_nearby_km * 1000},
            ).scalars()
        )
        for other in others:
            if other.id in nearby_ids:
                created += int(_add_relation(db, incident.id, other.id, 0.0, "nearby"))
    db.commit()
    return created


def related_for(db: Session, incident_id) -> list[dict]:
    rows = db.execute(
        select(IncidentRelation, Incident)
        .join(Incident, Incident.id == IncidentRelation.related_incident_id)
        .where(IncidentRelation.incident_id == incident_id)
    ).all()
    reverse = db.execute(
        select(IncidentRelation, Incident)
        .join(Incident, Incident.id == IncidentRelation.incident_id)
        .where(IncidentRelation.related_incident_id == incident_id)
    ).all()
    best: dict = {}
    for rel, incident in [*rows, *reverse]:
        if incident.id == incident_id:
            continue
        current = best.get(incident.id)
        if current is None or rel.similarity > current["similarity"]:
            best[incident.id] = {
                "incident": incident,
                "similarity": rel.similarity,
                "relation_type": rel.relation_type,
                "reviewed": rel.reviewed,
            }
    return sorted(best.values(), key=lambda item: item["similarity"], reverse=True)
