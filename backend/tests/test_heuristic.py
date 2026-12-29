from app.agent.heuristic import (
    apply_fields,
    detect_category,
    extract_location,
    extract_observed_at,
    is_generic_location,
)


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
