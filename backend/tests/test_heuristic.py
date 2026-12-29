from app.agent.heuristic import (
    HeuristicAgent,
    apply_fields,
    detect_category,
    extract_location,
    extract_observed_at,
    is_generic_location,
)
from app.agent.tools import Toolbox
from app.config import settings
from app.models import Incident
from app.services import append_turn, get_or_create_session


def test_ambiguous_colour_description_does_not_invent_cause():
    fields = {}
    apply_fields(fields, "The water near our community has changed colour.")
    assert fields["description"] == "The water near our community has changed colour."
    assert fields["category"] == "water_pollution"
    # "near our community" is too vague to record as a location
    assert fields.get("location_text") is None
    assert "chemical" not in str(fields).lower()


def test_extracts_named_location_and_time():
    assert extract_location("It's near Dunkwa.") == "Dunkwa"
    assert extract_location("near the Pra River") == "the Pra River"
    assert is_generic_location("our community")
    assert not is_generic_location("Dunkwa")
    assert extract_observed_at("Yesterday afternoon.").startswith("20")
    assert extract_observed_at("just a concern") is None


def test_category_detection():
    assert detect_category("galamsey excavators in the stream") == "mining"
    assert detect_category("people are dumping rubbish") == "waste_dumping"
    assert detect_category("they are cutting down trees in the forest") == "deforestation"
    assert detect_category("hello there") is None


def test_barge_in_correction_while_asked_ongoing_is_not_misread(db):
    agent = HeuristicAgent()
    call_sid = "CA-heuristic-barge"

    def say(text):
        session = get_or_create_session(db, call_sid)
        append_turn(db, session, "user", text)
        reply = agent.run(Toolbox(db, session, settings), text)
        append_turn(db, session, "assistant", reply)
        return reply

    assert "still happening" in say("The river water near Dunkwa turned brown yesterday.")
    # "Actually ..." must not be read as "stopped"; the location correction is kept.
    assert "still happening" in say("Actually it is near Awasu.")
    state = get_or_create_session(db, call_sid).state
    assert state["fields"]["location_text"] == "Awasu"
    assert state["fields"].get("ongoing_status", "unknown") == "unknown"

    summary = say("Yes, it is still happening.")
    assert "Awasu" in summary
    assert "ongoing" in summary
    saved = say("Yes, that's accurate.")
    assert "reference is FL-" in saved

    incident = db.query(Incident).filter(Incident.description.like("%Dunkwa%")).one()
    assert incident.location_text == "Awasu"
    assert incident.ongoing_status == "ongoing"
    assert incident.status == "PENDING_REVIEW"
