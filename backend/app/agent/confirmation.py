"""Deterministic confirmation detection shared by the heuristic and tools."""

from __future__ import annotations

import re

_AFFIRM = re.compile(
    r"\b(yes|yeah|yep|yup|correct|right|accurate|sure|okay|ok|exactly|confirmed|that's right|thats right)\b"
)
_NEG_START = re.compile(
    r"^(no|nope|not|wrong|incorrect|actually|wait|change|correction|that's wrong|thats wrong|not accurate)\b"
)
_UNKNOWN = re.compile(
    r"^(i don'?t know|i do not know|not sure|unsure|i can'?t remember|no idea|i don'?t remember)\b"
)


def is_affirmative(text: str) -> bool:
    low = text.lower().strip(" .!,")
    if _NEG_START.match(low):
        return False
    return bool(_AFFIRM.search(low))


def is_negative(text: str) -> bool:
    return bool(_NEG_START.match(text.lower().strip(" .!,")))


def is_unknown(text: str) -> bool:
    return bool(_UNKNOWN.match(text.lower().strip(" .!,")))
