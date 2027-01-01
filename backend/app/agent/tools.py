"""Validated agent tools. The model never touches SQL directly."""

from __future__ import annotations

import copy
import logging
import uuid

from sqlalchemy.orm import Session

from app.agent.confirmation import is_affirmative, is_negative
from app.config import Settings
from app.models import CallSession
from app.schemas import CATEGORY_LABELS, IncidentFields
from app.services import (
    create_incident,
    default_state,
    find_incident_by_idempotency_key,
    get_incident,
    related_incidents,
)

logger = logging.getLogger("flare.tools")


def missing_required_fields(fields: IncidentFields) -> list[str]:
    missing = []
    if not (fields.description or "").strip():
        missing.append("description")
    if not (fields.location_text or "").strip():
        missing.append("location_text")
    if not fields.category:
        missing.append("category")
    return missing


def build_summary(fields: IncidentFields) -> str:
    label = CATEGORY_LABELS.get(fields.category or "other", "Other")
    parts = [f"I have a possible {label.lower()} report."]
    if fields.description:
        parts.append(f"You observed: {fields.description.strip().rstrip('.')}.")
    if fields.location_text:
        parts.append(f"Location: {fields.location_text.strip().rstrip('.')}.")
    if fields.observed_at:
        parts.append(f"When: {fields.observed_at.date().isoformat()}.")
    if fields.ongoing_status and fields.ongoing_status != "unknown":
        parts.append(f"Still happening: {fields.ongoing_status}.")
    if fields.impact_observed:
        parts.append(f"Impact observed: {fields.impact_observed.strip().rstrip('.')}.")
    if fields.evidence_available is not None:
        parts.append("Evidence available: " + ("yes" if fields.evidence_available else "no") + ".")
    parts.append("Is that accurate?")
    return " ".join(parts)


class Toolbox:
    """Tools bound to one call session. All state changes are persisted."""

    def __init__(self, db: Session, call_session: CallSession, settings: Settings):
        self.db = db
        self.session = call_session
        self.settings = settings
        self.state = copy.deepcopy(call_session.state or default_state())
        self.state.setdefault("status", "collecting")
        self.state.setdefault("fields", {})
        self.state.setdefault("turn", 0)
        self.state.setdefault("skipped_fields", [])
        self.state.setdefault("proposal", None)
        self.state.setdefault("asked_field", None)
        self.state.setdefault("saved_reference", None)

    def persist(self) -> None:
        # Fresh object each time: SQLAlchemy does not track in-place JSON mutation.
        self.session.state = copy.deepcopy(self.state)
        self.db.commit()

    # --- tools -------------------------------------------------------------------

    def get_incident_categories(self) -> dict:
        return {
            "ok": True,
            "categories": [{"value": key, "label": label} for key, label in CATEGORY_LABELS.items()],
        }

    def validate_location(self, location_text: str = "") -> dict:
        cleaned = (location_text or "").strip()
        if len(cleaned) < 2:
            return {"ok": False, "error": "location_text is empty", "missing": "location_text"}
        # shortcut: no geocoder wired; coordinates stay null rather than being invented.
        return {
            "ok": True,
            "location_text": cleaned,
            "coordinates": None,
            "note": "Keep the caller's wording. Do not state coordinates.",
        }

    def propose_report(self, arguments: dict | None = None) -> dict:
        arguments = arguments or {}
        merged = dict(self.state.get("fields") or {})
        for key, value in arguments.items():
            if key in IncidentFields.model_fields and value is not None:
                merged[key] = value
            elif key in IncidentFields.model_fields and value is None and key in {"impact_observed"}:
                merged[key] = None
        try:
            fields = IncidentFields(**merged)
        except Exception as exc:
            return {"ok": False, "error": f"Invalid fields: {exc}"}

        missing = missing_required_fields(fields)
        if missing:
            return {
                "ok": False,
                "missing_fields": missing,
                "message": "Ask the caller for the missing details before proposing the summary.",
            }

        proposal_id = str(uuid.uuid4())
        self.state["fields"] = fields.model_dump(mode="json")
        self.state["proposal"] = {
            "id": proposal_id,
            "fields": fields.model_dump(mode="json"),
            "turn": int(self.state.get("turn", 0)),
        }
        self.state["status"] = "confirming"
        self.state["asked_field"] = None
        self.persist()
        return {
            "ok": True,
            "proposal_id": proposal_id,
            "summary": build_summary(fields),
            "next": "Read the summary back to the caller nearly verbatim and ask if it is accurate.",
        }

    def save_pending_incident(
        self, proposal_id: str | None = None, confirmed: bool = False
    ) -> dict:
        proposal = self.state.get("proposal")
        if not proposal or (proposal_id and proposal.get("id") != proposal_id):
            return {
                "ok": False,
                "error": "No matching summary proposal. Call propose_report first.",
            }
        if self.state.get("status") == "saved" and self.state.get("saved_reference"):
            return {
                "ok": True,
                "reference": self.state["saved_reference"],
                "status": "PENDING_REVIEW",
                "already_saved": True,
            }
        if int(self.state.get("turn", 0)) <= int(proposal.get("turn", 0)):
            return {
                "ok": False,
                "error": "The caller has not responded to the summary yet. Ask them to confirm or correct it.",
            }
        if confirmed is not True:
            return {
                "ok": False,
                "error": "Caller confirmation was not recorded. Ask the caller to confirm the summary.",
            }
        last_user = next(
            (
                str(turn.get("text") or "")
                for turn in reversed(self.session.transcript or [])
                if turn.get("role") == "user"
            ),
            "",
        )
        if not last_user or not is_affirmative(last_user) or is_negative(last_user):
            return {
                "ok": False,
                "error": "The caller's latest reply was not a clear confirmation. Ask them to confirm or correct the summary.",
            }
        try:
            fields = IncidentFields(**proposal.get("fields") or {})
        except Exception as exc:
            return {"ok": False, "error": f"Invalid proposal: {exc}"}

        idempotency_key = f"{self.session.twilio_call_sid}:{proposal['id']}"
        try:
            existing = find_incident_by_idempotency_key(self.db, idempotency_key)
            incident = existing or create_incident(
                self.db,
                fields,
                idempotency_key=idempotency_key,
                missing_fields=self.state.get("skipped_fields") or [],
            )
        except Exception:
            logger.exception("failed to save incident for %s", self.session.twilio_call_sid)
            try:
                self.db.rollback()
            except Exception:
                pass
            return {
                "ok": False,
                "error": "The report was NOT saved. Tell the caller it was not saved and to try again.",
            }

        self.state["status"] = "saved"
        self.state["saved_reference"] = incident.reference
        self.state["incident_id"] = str(incident.id)
        self.session.incident_id = incident.id
        self.persist()
        return {
            "ok": True,
            "reference": incident.reference,
            "status": incident.status,
            "already_saved": existing is not None,
            "note": "Pending human review. It has NOT been verified. Tell the caller this clearly.",
        }

    def _is_own_incident(self, incident_id: str) -> uuid.UUID | None:
        """Only the incident created by this call session is reachable from voice tools."""
        try:
            parsed = uuid.UUID(str(incident_id))
        except (ValueError, TypeError):
            return None
        if self.session.incident_id is None or parsed != self.session.incident_id:
            return None
        return parsed if get_incident(self.db, parsed) is not None else None

    def find_related_incidents(self, incident_id: str = "") -> dict:
        parsed = self._is_own_incident(incident_id)
        if parsed is None:
            return {"ok": False, "error": "incident not found"}
        # Other callers' descriptions/locations never cross into the voice channel.
        safe_fields = ("reference", "category_label", "status", "similarity", "relation_type", "reviewed")
        return {
            "ok": True,
            "related": [
                {key: item[key] for key in safe_fields if key in item}
                for item in related_incidents(self.db, parsed)
            ],
        }

    def get_submission_reference(self, incident_id: str = "") -> dict:
        parsed = self._is_own_incident(incident_id)
        if parsed is None:
            return {"ok": False, "error": "incident not found"}
        incident = get_incident(self.db, parsed)
        if incident is None:
            return {"ok": False, "error": "incident not found"}
        return {"ok": True, "reference": incident.reference, "status": incident.status}

    def execute(self, name: str, arguments: dict | None) -> dict:
        arguments = arguments or {}
        try:
            if name == "get_incident_categories":
                return self.get_incident_categories()
            if name == "validate_location":
                return self.validate_location(arguments.get("location_text", ""))
            if name == "propose_report":
                return self.propose_report(arguments)
            if name == "save_pending_incident":
                return self.save_pending_incident(
                    arguments.get("proposal_id"), confirmed=arguments.get("confirmed") is True
                )
            if name == "find_related_incidents":
                return self.find_related_incidents(arguments.get("incident_id", ""))
            if name == "get_submission_reference":
                return self.get_submission_reference(arguments.get("incident_id", ""))
            return {"ok": False, "error": f"Unknown tool: {name}"}
        except Exception:
            logger.exception("tool %s failed", name)
            return {"ok": False, "error": "Tool failed."}


def _fields_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "category": {
                "type": "string",
                "enum": list(CATEGORY_LABELS.keys()),
                "description": "Incident category.",
            },
            "description": {"type": "string", "description": "What the caller observed."},
            "location_text": {"type": "string", "description": "Community, landmark or water body."},
            "observed_at": {
                "type": "string",
                "description": "When it happened or was noticed, ISO date/time if known.",
            },
            "impact_observed": {"type": "string", "description": "Effects directly observed."},
            "ongoing_status": {
                "type": "string",
                "enum": ["ongoing", "stopped", "unknown"],
                "description": "Whether it is still happening.",
            },
            "evidence_available": {"type": "boolean", "description": "Photos, video or other evidence."},
            "follow_up_preference": {"type": "boolean", "description": "Caller wants follow-up."},
        },
    }


TOOL_SCHEMAS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "get_incident_categories",
            "description": "List the allowed incident categories.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "validate_location",
            "description": "Validate a caller-provided location string before recording it.",
            "parameters": {
                "type": "object",
                "properties": {"location_text": {"type": "string"}},
                "required": ["location_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_report",
            "description": (
                "Validate collected fields, store a summary proposal and return the summary to "
                "read back to the caller for confirmation."
            ),
            "parameters": _fields_schema(),
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_pending_incident",
            "description": (
                "Persist the proposed report as PENDING_REVIEW and return its reference. "
                "Only call after the caller confirmed the read-back summary."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "proposal_id": {"type": "string"},
                    "confirmed": {
                        "type": "boolean",
                        "description": "Set true only if the caller explicitly confirmed the summary.",
                    },
                },
                "required": ["proposal_id", "confirmed"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_related_incidents",
            "description": "List candidate related reports (ranking signals only; never merged).",
            "parameters": {
                "type": "object",
                "properties": {"incident_id": {"type": "string"}},
                "required": ["incident_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_submission_reference",
            "description": "Get the public reference for a saved incident.",
            "parameters": {
                "type": "object",
                "properties": {"incident_id": {"type": "string"}},
                "required": ["incident_id"],
            },
        },
    },
]
