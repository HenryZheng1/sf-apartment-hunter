"""Pydantic models shared by the agent, tools, API and eval."""
from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

# name -> (lat, lon, zip). Used to standardize names and to place fixture listings.
NEIGHBORHOODS: dict[str, tuple[float, float, str]] = {
    "Mission": (37.7599, -122.4148, "94110"),
    "SoMa": (37.7785, -122.4056, "94103"),
    "Mission Bay": (37.7706, -122.3911, "94158"),
    "Potrero Hill": (37.7605, -122.4009, "94107"),
    "Dogpatch": (37.7600, -122.3890, "94107"),
    "South Beach": (37.7810, -122.3900, "94107"),
    "Hayes Valley": (37.7759, -122.4245, "94102"),
    "Tenderloin": (37.7847, -122.4145, "94102"),
    "Nob Hill": (37.7930, -122.4161, "94109"),
    "Russian Hill": (37.8011, -122.4194, "94109"),
    "North Beach": (37.8061, -122.4103, "94133"),
    "Chinatown": (37.7941, -122.4078, "94108"),
    "Financial District": (37.7946, -122.3999, "94104"),
    "Marina": (37.8030, -122.4360, "94123"),
    "Pacific Heights": (37.7925, -122.4382, "94115"),
    "Western Addition": (37.7810, -122.4330, "94115"),
    "Lower Haight": (37.7719, -122.4310, "94117"),
    "Haight-Ashbury": (37.7692, -122.4481, "94117"),
    "Castro": (37.7609, -122.4350, "94114"),
    "Noe Valley": (37.7502, -122.4337, "94114"),
    "Bernal Heights": (37.7410, -122.4155, "94110"),
    "Glen Park": (37.7340, -122.4330, "94131"),
    "Excelsior": (37.7244, -122.4272, "94112"),
    "Bayview": (37.7300, -122.3900, "94124"),
    "Inner Sunset": (37.7625, -122.4660, "94122"),
    "Outer Sunset": (37.7554, -122.4944, "94122"),
    "Parkside": (37.7420, -122.4880, "94116"),
    "Inner Richmond": (37.7802, -122.4640, "94118"),
    "Outer Richmond": (37.7777, -122.4950, "94121"),
    "Twin Peaks": (37.7520, -122.4480, "94131"),
}

_ALIASES = {
    "soma": "SoMa", "south of market": "SoMa", "the mission": "Mission",
    "mission district": "Mission", "inner mission": "Mission", "fidi": "Financial District",
    "downtown": "Financial District", "the castro": "Castro", "the haight": "Haight-Ashbury",
    "haight": "Haight-Ashbury", "haight ashbury": "Haight-Ashbury", "upper haight": "Haight-Ashbury",
    "the marina": "Marina", "marina district": "Marina", "cow hollow": "Marina",
    "the sunset": "Outer Sunset", "sunset": "Outer Sunset", "sunset district": "Outer Sunset",
    "the richmond": "Inner Richmond", "richmond": "Inner Richmond", "richmond district": "Inner Richmond",
    "pac heights": "Pacific Heights", "potrero": "Potrero Hill", "bernal": "Bernal Heights",
    "the tenderloin": "Tenderloin", "nopa": "Western Addition", "fillmore": "Western Addition",
    "japantown": "Western Addition", "hayes": "Hayes Valley", "bayview hunters point": "Bayview",
    "hunters point": "Bayview", "noe": "Noe Valley", "rincon hill": "South Beach",
    "telegraph hill": "North Beach", "tendernob": "Nob Hill", "lower nob hill": "Nob Hill",
}
_BY_KEY = {re.sub(r"[^a-z]", "", n.lower()): n for n in NEIGHBORHOODS}
_BY_KEY.update({re.sub(r"[^a-z]", "", a): n for a, n in _ALIASES.items()})


def standardize_neighborhood(name: str | None) -> str | None:
    """Map a free-text neighborhood to a known name, or None if unknown."""
    if not name:
        return None
    return _BY_KEY.get(re.sub(r"[^a-z]", "", name.lower()))


Mode = Literal["transit", "walk", "bike", "drive"]
COMPONENTS = ("price", "commute", "semantic", "building", "safety")


class Commute(BaseModel):
    place: str = Field(min_length=1, max_length=120)
    max_minutes: int = Field(ge=1, le=120)
    mode: Mode = "transit"


class Filters(BaseModel):
    min_price: int | None = Field(None, ge=300, le=20000)
    max_price: int | None = Field(None, ge=300, le=20000)
    beds: list[int] | None = None          # each 0..6, 0 = studio
    min_baths: float | None = Field(None, ge=0, le=6)
    neighborhoods: list[str] | None = None  # must match known names
    commute: Commute | None = None
    soft: str | None = Field(None, max_length=300)  # "bright, quiet, near a park" -> vector search
    importance: dict[str, Literal["low", "normal", "high"]] = {}

    @field_validator("beds")
    @classmethod
    def _beds(cls, v):
        if v is None:
            return v
        if any(b < 0 or b > 6 for b in v):
            raise ValueError("beds must each be between 0 (studio) and 6")
        return sorted(set(v)) or None

    @field_validator("neighborhoods")
    @classmethod
    def _hoods(cls, v):
        if v is None:
            return v
        out = []
        for n in v:
            std = standardize_neighborhood(n)
            if not std:
                raise ValueError(f"unknown neighborhood: {n}")
            if std not in out:
                out.append(std)
        return out or None

    @field_validator("importance")
    @classmethod
    def _importance(cls, v):
        bad = [k for k in v if k not in COMPONENTS]
        if bad:
            raise ValueError(f"unknown importance keys: {bad}")
        return v

    def problems(self) -> list[str]:
        """Rule checks beyond field bounds. Non-empty means ask a clarifying question."""
        out = []
        if self.min_price and self.max_price and self.min_price > self.max_price:
            out.append(f"your minimum price (${self.min_price:,}) is above your maximum (${self.max_price:,})")
        return out


Level = Literal["low", "normal", "high"]


class ImportanceUpdate(BaseModel):
    """How much the user says each ranking component matters. Only set what they mention."""
    price: Level | None = None
    commute: Level | None = None
    semantic: Level | None = None
    building: Level | None = None
    safety: Level | None = None


class ParsedQuery(BaseModel):
    """What the LLM extracts from one message. Loose on purpose; Filters validates it."""
    min_price: int | None = None
    max_price: int | None = None
    beds: list[int] | None = Field(None, description="0 = studio")
    min_baths: float | None = None
    neighborhoods: list[str] | None = None
    commute_place: str | None = None
    commute_max_minutes: int | None = None
    commute_mode: Mode | None = None
    soft: str | None = Field(None, description="soft preferences like 'bright, quiet'")
    importance: ImportanceUpdate | None = None
    clear: list[str] = Field(default_factory=list, description="filter fields the user wants removed")
    conflict: str | None = Field(None, description="set if the message contradicts itself")


Intent = Literal["search", "refine", "listing_question", "draft_inquiry", "help", "out_of_scope"]


class Route(BaseModel):
    intent: Intent
    confidence: float = Field(description="0 to 1")
    listing_id: str | None = Field(None, description="listing the message refers to, if any")
    safety: Literal["none", "fair_housing", "privacy"] = "none"


class ComponentScore(BaseModel):
    score: float
    weight: float


class ScoreBreakdown(BaseModel):
    total: float
    components: dict[str, ComponentScore]


class Listing(BaseModel):
    id: str
    source: str
    url: str | None = None
    address: str
    unit: str | None = None
    zip: str | None = None
    neighborhood: str | None = None
    lat: float
    lon: float
    price: int
    beds: int
    baths: float | None = None
    sqft: int | None = None
    description: str = ""
    photos: list[str] = []
    contact_name: str | None = None
    contact_phone: str | None = None
    contact_email: str | None = None
    listed_date: str | None = None
    dup_info: dict[str, Any] = {}
    scam_score: int = 0
    scam_level: Literal["low", "medium", "high"] = "low"
    scam_reasons: list[str] = []
    injection_flag: bool = False
    # filled in per query
    commute: dict[str, Any] | None = None
    building: dict[str, Any] | None = None
    deal: dict[str, Any] | None = None
    score: ScoreBreakdown | None = None
    semantic: float | None = None


class Event(BaseModel):
    id: int | None = None
    ts: str
    node: str
    summary: str
    status: Literal["ok", "warn", "error"] = "ok"
    ms: int = 0


class ChatResponse(BaseModel):
    reply: str
    filters: Filters
    results: list[Listing] = []
    flagged: list[Listing] = []
    events: list[Event] = []
    kind: Literal["answer", "clarify", "refusal", "error"] = "answer"


class Draft(BaseModel):
    subject: str
    body: str
