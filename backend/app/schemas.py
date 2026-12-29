from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Category = Literal["mining", "water_pollution", "waste_dumping", "deforestation", "other"]
OngoingStatus = Literal["ongoing", "stopped", "unknown"]
Decision = Literal["verified", "rejected", "needs_information"]

CATEGORY_LABELS: dict[str, str] = {
    "mining": "Mining",
    "water_pollution": "Water pollution",
    "waste_dumping": "Waste dumping",
    "deforestation": "Deforestation",
    "other": "Other",
}
ONGOING_VALUES = ("ongoing", "stopped", "unknown")
STATUS_VALUES = ("PENDING_REVIEW", "UNDER_REVIEW", "VERIFIED", "REJECTED", "NEEDS_INFORMATION")
DECISION_TO_STATUS = {
    "verified": "VERIFIED",
    "rejected": "REJECTED",
    "needs_information": "NEEDS_INFORMATION",
}


class IncidentFields(BaseModel):
    category: Category | None = None
    description: str | None = None
    location_text: str | None = None
    observed_at: datetime | None = None
    impact_observed: str | None = None
    ongoing_status: OngoingStatus = "unknown"
    evidence_available: bool | None = None
    follow_up_preference: bool | None = None


class IncidentCreate(IncidentFields):
    category: Category
    description: str = Field(min_length=1)
    location_text: str = Field(min_length=1)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)


class ReviewUpdate(BaseModel):
    decision: Decision
    note: str | None = Field(default=None, max_length=4000)


class LoginRequest(BaseModel):
    email: str
    password: str
