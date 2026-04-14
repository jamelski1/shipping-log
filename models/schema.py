"""
Pydantic models for the Strait of Hormuz shipping-log dataset.

Every record in hormuz_shipping_log.jsonl conforms to `ShippingLogEntry`.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field, field_validator


# ── Enums ────────────────────────────────────────────────────────────────────

class EventType(str, Enum):
    BASELINE = "baseline"
    TRAFFIC_SLOWDOWN = "traffic_slowdown"
    TRAFFIC_DISRUPTION = "traffic_disruption"
    SHIP_TURNAROUNDS = "ship_turnarounds"
    MILITARY_POSTURING = "military_posturing"
    CONFLICT_EVENT = "conflict_event"
    POLICY_ACTION = "policy_action"
    MARKET_REACTION = "market_reaction"


class EscalationSignal(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class RollingTrend(str, Enum):
    INCREASING = "increasing"
    STABLE = "stable"
    DECREASING = "decreasing"


# ── Sub-models ───────────────────────────────────────────────────────────────

class ShipActivity(BaseModel):
    estimated_total: Optional[int] = None
    tankers_transiting: Optional[int] = None
    tankers_waiting: Optional[int] = None
    turnarounds: Optional[int] = None


class OilMarket(BaseModel):
    brent: Optional[float] = None
    wti: Optional[float] = None
    price_change_pct: Optional[float] = Field(
        default=None,
        description="Percentage change from previous entry",
    )


# ── Main record ──────────────────────────────────────────────────────────────

class ShippingLogEntry(BaseModel):
    """One time-slice observation for the dataset."""

    timestamp_utc: datetime = Field(
        description="UTC timestamp for the centre of the observation window",
    )
    time_window: Optional[str] = Field(
        default=None,
        description="Human-readable window, e.g. '2024-01-15T00:00Z → 2024-01-15T06:00Z'",
    )
    event_type: EventType
    location: str = "Strait of Hormuz"

    ship_activity: ShipActivity = Field(default_factory=ShipActivity)
    military_activity: Optional[str] = None
    incident_type: Optional[str] = None

    oil_market: OilMarket = Field(default_factory=OilMarket)

    narrative_summary: str = Field(
        description="Brief prose description of the observation",
    )
    key_actors: list[str] = Field(default_factory=list)

    # Derived features
    disruption_index: int = Field(
        ge=0, le=100,
        description="0 = normal, 50 = partial disruption, 100 = full halt",
    )
    escalation_signal: EscalationSignal
    rolling_trend: Optional[RollingTrend] = Field(
        default=None,
        description="Compared to previous entry: increasing / stable / decreasing",
    )
    confidence: float = Field(
        ge=0.0, le=1.0,
        description="Data quality confidence score",
    )
    sources: list[str] = Field(
        default_factory=list,
        description="URLs or citation strings for provenance",
    )

    @field_validator("timestamp_utc", mode="before")
    @classmethod
    def ensure_utc(cls, v: datetime | str) -> datetime:
        if isinstance(v, str):
            v = datetime.fromisoformat(v)
        if v.tzinfo is None:
            v = v.replace(tzinfo=timezone.utc)
        return v

    def to_jsonl(self) -> str:
        """Serialize to a single JSON line (ISO-8601 timestamps)."""
        return self.model_dump_json()


# ── Log file I/O ─────────────────────────────────────────────────────────────

DEFAULT_LOG_PATH = Path("hormuz_shipping_log.jsonl")


def append_entry(entry: ShippingLogEntry, path: Path = DEFAULT_LOG_PATH) -> None:
    """Append a single entry, deduplicating by timestamp + event_type."""
    existing_keys: set[str] = set()
    if path.exists():
        with open(path) as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                obj = json.loads(line)
                existing_keys.add(f"{obj['timestamp_utc']}|{obj['event_type']}")

    key = f"{entry.timestamp_utc.isoformat()}|{entry.event_type.value}"
    if key in existing_keys:
        return  # deduplicated

    with open(path, "a") as fh:
        fh.write(entry.to_jsonl() + "\n")


def read_log(path: Path = DEFAULT_LOG_PATH) -> list[ShippingLogEntry]:
    """Read the full log back into validated model instances."""
    entries: list[ShippingLogEntry] = []
    if not path.exists():
        return entries
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            entries.append(ShippingLogEntry.model_validate_json(line))
    return entries
