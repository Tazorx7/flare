"""Deterministic local agent used when no LLM key is configured (dev, tests, fallback).

It asks one question at a time, confirms a summary, then saves through the same
validated tools as the LLM agent. It never invents causes or locations.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

from app.agent.tools import Toolbox

_AFFIRM = re.compile(
    r"\b(yes|yeah|yep|yup|correct|right|accurate|sure|okay|ok|exactly|confirmed|that's right|thats right)\b"
)
_NEG_START = re.compile(
    r"^(no|nope|not|wrong|incorrect|actually|wait|change|correction|that's wrong|thats wrong|not accurate)\b"
)
_CORRECTION_START = re.compile(r"^(actually|wait|hold on|sorry|correction|let me correct|change)\b")
_BARE_NO = re.compile(r"^(no|nope)\b")
_UNKNOWN = re.compile(
    r"^(i don'?t know|i do not know|not sure|unsure|i can'?t remember|no idea|i don'?t remember)\b"
)
_LOC_RE = re.compile(
    r"\b(?:near|around|close to|next to|by|in|at)\s+((?:the\s+|our\s+|my\s+)?[A-Za-z][A-Za-z' \-]{1,50})"
)
_LOC_TRIM = re.compile(
    r"\b(?:has|have|had|is|are|was|were|changed|change|turned|turns|looks?|smells?"
    r"|because|and|but|which|that|where|when|since|after|before|yesterday|today"
    r"|this morning|this afternoon|this evening|last night|last week)\b.*",
    re.I,
)
_GENERIC_LOCATIONS = {
    "our community", "the community", "my community", "community", "here", "there", "home",
    "my house", "the river", "a river", "the area", "my area", "our area", "the water",
    "the water body", "the village", "our village", "my village", "the road", "a place",
}
_PLACE_NOUNS = {"community", "village", "town", "area", "place", "river", "stream", "water", "lake", "lagoon", "sea", "ocean", "forest"}
_CATEGORY_KEYWORDS = [
    ("mining", r"\b(mine|mines|mining|galamsey|excavator|excavators|mercury|quarry)\b"),
    ("water_pollution", r"\b(river|stream|lake|lagoon|sea|ocean|water|fish|fishing|brown|black|oily|oil|discolo\w*|colour|color|chemical|spill|smell|odou?r)\b"),
    ("waste_dumping", r"\b(dump|dumping|waste|trash|garbage|rubbish|refuse|litter|littering|plastic)\b"),
    ("deforestation", r"\b(tree|trees|logging|log|logs|deforest\w*|forest|cut down|charcoal|felling)\b"),
]


def is_affirmative(text: str) -> bool:
    low = text.lower().strip(" .!,")
    if _NEG_START.match(low):
        return False
    return bool(_AFFIRM.search(low))


def is_negative(text: str) -> bool:
    return bool(_NEG_START.match(text.lower().strip(" .!,")))


def is_unknown(text: str) -> bool:
    return bool(_UNKNOWN.match(text.lower().strip(" .!,")))


def detect_category(text: str) -> str | None:
    low = text.lower()
    for value, pattern in _CATEGORY_KEYWORDS:
        if re.search(pattern, low):
            return value
    return None


def detect_ongoing(text: str, asked: str | None = None) -> str | None:
    low = text.lower()
    if re.search(r"\b(stopped|no longer|not anymore|ended|finished|over now)\b", low):
        return "stopped"
    if re.search(r"\b(still|ongoing|continuing|continues|keeps|hasn'?t stopped|not stopped)\b", low):
        return "ongoing"
    if asked == "ongoing_status":
        if is_affirmative(text):
            return "ongoing"
        if is_negative(text):
            return "stopped"
    return None


def extract_observed_at(text: str, now: datetime | None = None) -> str | None:
    low = text.lower()
    now = now or datetime.now(UTC)
    day = None
    if re.search(r"\byesterday\b|\blast night\b", low):
        day = now.date() - timedelta(days=1)
    elif re.search(r"\b(today|this morning|this afternoon|this evening|just now|tonight)\b", low):
        day = now.date()
    elif re.search(r"\blast week\b", low):
        day = now.date() - timedelta(days=7)
    else:
        match = re.search(r"\b(\d{1,2})\s+days?\s+ago\b", low)
        if match:
            day = now.date() - timedelta(days=int(match.group(1)))
        else:
            match = re.search(r"\b([A-Za-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b", low)
            if match:
                try:
                    day = datetime.strptime(
                        f"{match.group(1)} {match.group(2)} {match.group(3)}", "%B %d %Y"
                    ).date()
                except ValueError:
                    day = None
    if day is None:
        return None
    return datetime(day.year, day.month, day.day, 12, 0, tzinfo=UTC).isoformat()


def extract_location(text: str) -> str | None:
    match = _LOC_RE.search(text)
    if not match:
        return None
    value = _LOC_TRIM.sub("", match.group(1)).strip(" .,!?;:")
    value = re.sub(r"\s+", " ", value)
    return value if len(value) >= 2 else None


def is_generic_location(value: str) -> bool:
    low = value.lower().strip(" .")
    if low in _GENERIC_LOCATIONS:
        return True
    words = low.split()
    return len(words) <= 2 and bool(words) and words[-1] in _PLACE_NOUNS


def apply_fields(fields: dict, text: str, asked: str | None = None) -> None:
    if not (fields.get("description") or "").strip():
        fields["description"] = text.strip()
    if not fields.get("category"):
        fields["category"] = detect_category(text) or "other"
    if not fields.get("location_text"):
        location = extract_location(text)
        if location and (asked == "location_text" or not is_generic_location(location)):
            fields["location_text"] = location
    when = extract_observed_at(text)
    if when and not fields.get("observed_at"):
        fields["observed_at"] = when
    if fields.get("ongoing_status", "unknown") == "unknown":
        status = detect_ongoing(text)
        if status:
            fields["ongoing_status"] = status
    low = text.lower()
    if fields.get("evidence_available") is None and re.search(
        r"\b(photo|photos|picture|pictures|video|videos|recording)\b", low
    ):
        fields["evidence_available"] = True
    if fields.get("follow_up_preference") is None and re.search(
        r"\b(call me back|follow up|follow-up|contact me)\b", low
    ):
        fields["follow_up_preference"] = True


def apply_correction(fields: dict, text: str) -> None:
    low = text.lower()
    changed = False
    if re.search(r"\b(location|near|around|close to|next to|by|in|at)\b", low):
        location = extract_location(text)
        if location and not is_generic_location(location):
            fields["location_text"] = location
            changed = True
        elif "location" in low:
            candidate = re.sub(r"^.*?\blocation\b\s*(?:is|was|to)?\s*", "", text, flags=re.I)
            candidate = candidate.strip(" .?!,")
            if candidate:
                fields["location_text"] = candidate
                changed = True
    when = extract_observed_at(text)
    if when:
        fields["observed_at"] = when
        changed = True
    if re.search(r"\b(still|ongoing|stopped|no longer|not anymore)\b", low):
        status = detect_ongoing(text)
        if status:
            fields["ongoing_status"] = status
            changed = True
    category = detect_category(text)
    if category and category != fields.get("category"):
        fields["category"] = category
        changed = True
    if not changed:
        bare = _CORRECTION_START.sub("", text.strip(), count=1).strip(" .,!?")
        if bare and not re.fullmatch(
            r"(yes|yeah|yep|yup|no|nope|ok|okay|right|correct|wrong|not really)", bare, re.I
        ):
            fields["description"] = text.strip()


def _add_skipped(state: dict, field: str) -> None:
    skipped = list(state.get("skipped_fields") or [])
    if field not in skipped:
        skipped.append(field)
    state["skipped_fields"] = skipped


def _advance(toolbox: Toolbox) -> str:
    state = toolbox.state
    fields = state["fields"]
    skipped = set(state.get("skipped_fields") or [])
    if not (fields.get("description") or "").strip():
        state["asked_field"] = "description"
        toolbox.persist()
        return "What did you observe?"
    if not fields.get("location_text") and "location_text" not in skipped:
        state["asked_field"] = "location_text"
        toolbox.persist()
        return "What community, landmark, or water body is it near?"
    if not fields.get("observed_at") and "observed_at" not in skipped:
        state["asked_field"] = "observed_at"
        toolbox.persist()
        return "When did you first notice this?"
    if fields.get("ongoing_status", "unknown") == "unknown" and "ongoing_status" not in skipped:
        state["asked_field"] = "ongoing_status"
        toolbox.persist()
        return "Is it still happening now?"
    state["asked_field"] = None
    result = toolbox.propose_report(dict(fields))
    if result.get("ok"):
        return result["summary"]
    missing = result.get("missing_fields") or []
    if missing:
        _add_skipped(state, missing[0])
    toolbox.persist()
    return _advance(toolbox)


def _chunks(text: str) -> list[str]:
    parts = [p for p in re.split(r"(?<=[.!?])\s+", text.strip()) if p]
    if not parts:
        return [text]
    return [part + (" " if index < len(parts) - 1 else "") for index, part in enumerate(parts)]


class HeuristicAgent:
    async def respond(self, toolbox: Toolbox, utterance: str) -> AsyncIterator[str]:
        for chunk in _chunks(self.run(toolbox, utterance)):
            yield chunk

    def run(self, toolbox: Toolbox, utterance: str) -> str:
        state = toolbox.state
        fields = state["fields"]
        text = utterance.strip()

        if state.get("status") == "saved":
            return (
                "Your report is already recorded for human review, with reference "
                f"{state.get('saved_reference')}. It is still pending review."
            )

        if state.get("status") == "confirming":
            if is_affirmative(text):
                result = toolbox.save_pending_incident((state.get("proposal") or {}).get("id"))
                if result.get("ok"):
                    return (
                        "Thank you. Your report has been recorded for human review. "
                        f"Your reference is {result['reference']}. "
                        "This does not yet mean the incident has been verified."
                    )
                return (
                    "I'm sorry, I could not save your report right now. It has not been recorded. "
                    "Please try again shortly."
                )
            if is_negative(text):
                apply_correction(fields, text)
                state["proposal"] = None
                state["status"] = "collecting"
                return "Thank you for the correction. " + _advance(toolbox)
            return "Please tell me if the summary is accurate, or tell me what to correct."

        asked = state.get("asked_field")
        if asked and is_unknown(text):
            _add_skipped(state, asked)
            state["asked_field"] = None
            toolbox.persist()
            return _advance(toolbox)

        low = text.lower().strip(" .!,")
        if asked and (
            _CORRECTION_START.match(low) or (asked != "ongoing_status" and _BARE_NO.match(low))
        ):
            # Barge-in correction answers a different question; keep the pending one open.
            apply_correction(fields, text)
            state["asked_field"] = None
            toolbox.persist()
            return _advance(toolbox)

        if asked == "ongoing_status":
            fields["ongoing_status"] = detect_ongoing(text, "ongoing_status") or "unknown"
            if fields["ongoing_status"] == "unknown":
                _add_skipped(state, "ongoing_status")
            state["asked_field"] = None
            toolbox.persist()
            return _advance(toolbox)

        apply_fields(fields, text, asked)
        if asked == "location_text" and not fields.get("location_text"):
            candidate = text.strip(" .?!,")
            if candidate and len(candidate) <= 60 and not is_generic_location(candidate):
                fields["location_text"] = candidate
        if asked == "location_text" and not fields.get("location_text"):
            _add_skipped(state, "location_text")
        if asked == "observed_at" and not fields.get("observed_at"):
            _add_skipped(state, "observed_at")
        state["asked_field"] = None
        toolbox.persist()
        return _advance(toolbox)
