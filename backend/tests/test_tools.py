
import app.agent.tools as tools_module
from app.agent.tools import Toolbox
from app.config import settings
from app.models import Incident
from app.services import append_turn, get_or_create_session


def make_toolbox(db, sid="CA-tools-1"):
    session = get_or_create_session(db, sid)
    return session, Toolbox(db, session, settings)


def test_propose_requires_fields_and_saves_only_after_caller_turn(db):
    session, toolbox = make_toolbox(db)
    missing = toolbox.propose_report({"description": "Brown river water"})
    assert missing["ok"] is False
    assert "location_text" in missing["missing_fields"]
    assert "category" in missing["missing_fields"]

    proposed = toolbox.propose_report(
        {
            "description": "Brown river water",
            "category": "water_pollution",
            "location_text": "Dunkwa",
        }
    )
    assert proposed["ok"] is True
    assert "Is that accurate?" in proposed["summary"]
    assert set(proposed["summary"].split(". "))  # human-readable readback

    # Caller has not answered the summary yet -> must not save
    blocked = toolbox.save_pending_incident(proposed["proposal_id"], confirmed=True)
    assert blocked["ok"] is False

    append_turn(db, session, "user", "Yes, that's accurate.")
    confirmed = Toolbox(db, session, settings).save_pending_incident(
        proposed["proposal_id"], confirmed=True
    )
    assert confirmed["ok"] is True
    assert confirmed["reference"].startswith("FL-")
    assert confirmed["status"] == "PENDING_REVIEW"

    incident = db.get(Incident, session.incident_id)
    assert incident is not None
    assert incident.status == "PENDING_REVIEW"
    assert incident.description == "Brown river water"
    assert incident.category == "water_pollution"
    assert incident.location_text == "Dunkwa"


def test_retry_does_not_duplicate(db):
    session, toolbox = make_toolbox(db, "CA-tools-retry")
    proposed = toolbox.propose_report(
        {
            "description": "Dead fish in the stream",
            "category": "water_pollution",
            "location_text": "Dunkwa",
        }
    )
    append_turn(db, session, "user", "Yes")
    first = Toolbox(db, session, settings).save_pending_incident(
        proposed["proposal_id"], confirmed=True
    )
    assert first["ok"] is True

    # Same proposal again (reconnect / repeated tool call)
    second = Toolbox(db, session, settings).save_pending_incident(
        proposed["proposal_id"], confirmed=True
    )
    assert second["ok"] is True
    assert second["reference"] == first["reference"]
    assert second["already_saved"] is True

    count = db.query(Incident).filter(Incident.idempotency_key.like("CA-tools-retry:%")).count()
    assert count == 1


def test_database_failure_never_claims_saved(db, monkeypatch):
    session, toolbox = make_toolbox(db, "CA-tools-fail")
    proposed = toolbox.propose_report(
        {
            "description": "Waste dumped by the road",
            "category": "waste_dumping",
            "location_text": "Dunkwa",
        }
    )
    append_turn(db, session, "user", "Yes")

    def boom(*args, **kwargs):
        raise RuntimeError("database is down")

    monkeypatch.setattr(tools_module, "create_incident", boom)
    failed = Toolbox(db, session, settings).save_pending_incident(
        proposed["proposal_id"], confirmed=True
    )
    assert failed["ok"] is False
    assert "reference" not in failed
    assert db.query(Incident).count() == 0
    refreshed = get_or_create_session(db, "CA-tools-fail")
    assert refreshed.state.get("status") != "saved"
    assert refreshed.state.get("saved_reference") is None


def test_related_and_reference_tools(db):
    session, toolbox = make_toolbox(db, "CA-tools-related")
    proposed = toolbox.propose_report(
        {
            "description": "River water turned brown near the bridge",
            "category": "water_pollution",
            "location_text": "Dunkwa",
        }
    )
    append_turn(db, session, "user", "Yes")
    saved = Toolbox(db, session, settings).save_pending_incident(
        proposed["proposal_id"], confirmed=True
    )
    incident_id = str(session.incident_id)

    ref = toolbox.get_submission_reference(incident_id)
    assert ref == {"ok": True, "reference": saved["reference"], "status": "PENDING_REVIEW"}
    related = toolbox.find_related_incidents(incident_id)
    assert related["ok"] is True
    assert isinstance(related["related"], list)
    assert toolbox.get_submission_reference("not-a-uuid")["ok"] is False
    assert len(toolbox.get_incident_categories()["categories"]) == 5
    assert toolbox.validate_location("")["ok"] is False


def test_voice_tools_require_confirmation_and_stay_scoped(db):
    from app.schemas import IncidentFields
    from app.services import create_incident

    other = create_incident(
        db,
        IncidentFields(
            category="water_pollution",
            description="River water turned brown near the bridge again",
            location_text="Secret village",
        ),
    )
    session, toolbox = make_toolbox(db, "CA-tools-scope")
    proposed = toolbox.propose_report(
        {
            "description": "River water turned brown near the bridge",
            "category": "water_pollution",
            "location_text": "Dunkwa",
        }
    )
    assert proposed["ok"] is True

    append_turn(db, session, "user", "Yes, that's accurate.")
    missing_flag = Toolbox(db, session, settings).save_pending_incident(
        proposed["proposal_id"]
    )
    assert missing_flag["ok"] is False

    append_turn(db, session, "user", "No, that's wrong.")
    negative = Toolbox(db, session, settings).save_pending_incident(
        proposed["proposal_id"], confirmed=True
    )
    assert negative["ok"] is False

    append_turn(db, session, "user", "Yes, that's accurate.")
    saved = Toolbox(db, session, settings).save_pending_incident(
        proposed["proposal_id"], confirmed=True
    )
    assert saved["ok"] is True
    own_id = str(session.incident_id)

    assert toolbox.get_submission_reference(str(other.id))["ok"] is False
    assert toolbox.find_related_incidents(str(other.id))["ok"] is False
    related = toolbox.find_related_incidents(own_id)
    assert related["ok"] is True
    for item in related["related"]:
        assert "description" not in item
        assert "location_text" not in item


def test_oversized_field_is_rejected(db):
    _, toolbox = make_toolbox(db, "CA-tools-long")
    result = toolbox.propose_report(
        {
            "description": "x" * 2001,
            "category": "water_pollution",
            "location_text": "Dunkwa",
        }
    )
    assert result["ok"] is False
