"""
Classify news events into structured EventType categories and compute
derived features (disruption_index, escalation_signal, rolling_trend).

This uses keyword-based heuristics. For production use, replace the
classifier with a fine-tuned NLP model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from models.schema import EscalationSignal, EventType, RollingTrend


# ── Keyword patterns for event classification ────────────────────────────────

_PATTERNS: list[tuple[EventType, list[str]]] = [
    (EventType.CONFLICT_EVENT, [
        r"attack\b", r"strike\b", r"struck\b", r"missile", r"drone strike",
        r"bomb\b", r"explosion", r"killed", r"casualties",
        r"war\b", r"warfare", r"combat",
    ]),
    (EventType.MILITARY_POSTURING, [
        r"military\b", r"naval\b", r"warship", r"carrier group",
        r"deployment", r"exercise", r"drill\b", r"fleet\b",
        r"patrol\b", r"surveillance", r"fighter jet", r"aircraft carrier",
        r"irgc", r"revolutionary guard", r"fifth fleet",
    ]),
    (EventType.SHIP_TURNAROUNDS, [
        r"turnaround", r"turn around", r"diverted", r"reroute",
        r"avoid.*strait", r"cape of good hope", r"alternative route",
    ]),
    (EventType.TRAFFIC_DISRUPTION, [
        r"seiz\w+", r"detain\w+", r"board\w+ vessel", r"impound",
        r"block\w+.*strait", r"shut.*down", r"halt\w+.*traffic",
        r"suspende?d?\b.*shipping", r"disrupt\w+",
    ]),
    (EventType.TRAFFIC_SLOWDOWN, [
        r"slow\w*down", r"delay\w*", r"queue", r"waiting",
        r"congestion", r"backed up", r"bottleneck",
    ]),
    (EventType.POLICY_ACTION, [
        r"sanction\w*", r"embargo", r"executive order", r"policy",
        r"legislation", r"agreement", r"treaty", r"diplomat\w*",
        r"statement\b", r"announce\w*", r"condemn\w*", r"resolution",
    ]),
    (EventType.MARKET_REACTION, [
        r"oil price", r"crude.*price", r"brent.*\$", r"wti.*\$",
        r"price spike", r"price surge", r"market react",
        r"insurance.*rate", r"premium.*increase", r"risk premium",
    ]),
]

# Compiled patterns
_COMPILED_PATTERNS: list[tuple[EventType, list[re.Pattern]]] = [
    (event_type, [re.compile(p, re.IGNORECASE) for p in patterns])
    for event_type, patterns in _PATTERNS
]


def classify_event(title: str, summary: str) -> tuple[EventType, float]:
    """
    Classify text into an EventType using keyword matching.

    Returns (event_type, confidence) where confidence reflects how many
    patterns matched.
    """
    text = f"{title} {summary}"
    best_type = EventType.BASELINE
    best_score = 0

    for event_type, patterns in _COMPILED_PATTERNS:
        matches = sum(1 for p in patterns if p.search(text))
        if matches > best_score:
            best_score = matches
            best_type = event_type

    # Confidence scales with number of keyword matches
    if best_score == 0:
        return EventType.BASELINE, 0.3
    elif best_score == 1:
        return best_type, 0.5
    elif best_score == 2:
        return best_type, 0.7
    else:
        return best_type, 0.85


# ── Escalation signal ────────────────────────────────────────────────────────

_ESCALATION_MAP: dict[EventType, EscalationSignal] = {
    EventType.BASELINE: EscalationSignal.LOW,
    EventType.TRAFFIC_SLOWDOWN: EscalationSignal.LOW,
    EventType.MARKET_REACTION: EscalationSignal.LOW,
    EventType.POLICY_ACTION: EscalationSignal.MEDIUM,
    EventType.MILITARY_POSTURING: EscalationSignal.MEDIUM,
    EventType.SHIP_TURNAROUNDS: EscalationSignal.MEDIUM,
    EventType.TRAFFIC_DISRUPTION: EscalationSignal.HIGH,
    EventType.CONFLICT_EVENT: EscalationSignal.HIGH,
}


def compute_escalation(event_type: EventType, text: str) -> EscalationSignal:
    """Determine escalation signal from event type and text content."""
    base = _ESCALATION_MAP.get(event_type, EscalationSignal.LOW)

    # Upgrade if text contains strong conflict indicators
    high_indicators = ["attack", "strike", "seizure", "hostage", "war",
                       "missile", "explosion", "killed"]
    if any(ind in text.lower() for ind in high_indicators):
        return EscalationSignal.HIGH

    return base


# ── Disruption index ─────────────────────────────────────────────────────────

_DISRUPTION_BASE: dict[EventType, int] = {
    EventType.BASELINE: 5,
    EventType.TRAFFIC_SLOWDOWN: 30,
    EventType.MARKET_REACTION: 20,
    EventType.POLICY_ACTION: 25,
    EventType.MILITARY_POSTURING: 40,
    EventType.SHIP_TURNAROUNDS: 55,
    EventType.TRAFFIC_DISRUPTION: 70,
    EventType.CONFLICT_EVENT: 85,
}


def compute_disruption_index(
    event_type: EventType,
    escalation: EscalationSignal,
    oil_price_change_pct: Optional[float] = None,
) -> int:
    """
    Compute a 0-100 disruption index.

    Combines the event type baseline with escalation modifier and
    oil price movement as a market signal.
    """
    base = _DISRUPTION_BASE.get(event_type, 10)

    # Escalation modifier
    if escalation == EscalationSignal.HIGH:
        base = min(base + 15, 100)
    elif escalation == EscalationSignal.MEDIUM:
        base = min(base + 5, 100)

    # Oil price spike modifier (large price jumps indicate real disruption)
    if oil_price_change_pct is not None:
        abs_change = abs(oil_price_change_pct)
        if abs_change > 5:
            base = min(base + 15, 100)
        elif abs_change > 3:
            base = min(base + 10, 100)
        elif abs_change > 1:
            base = min(base + 5, 100)

    return base


# ── Rolling trend ────────────────────────────────────────────────────────────

def compute_rolling_trend(
    current_disruption: int,
    previous_disruption: Optional[int],
) -> RollingTrend:
    """Compare current disruption index to previous to determine trend."""
    if previous_disruption is None:
        return RollingTrend.STABLE

    delta = current_disruption - previous_disruption
    if delta > 10:
        return RollingTrend.INCREASING
    elif delta < -10:
        return RollingTrend.DECREASING
    return RollingTrend.STABLE


# ── Key actor extraction ─────────────────────────────────────────────────────

_ACTORS = [
    "Iran", "IRGC", "Revolutionary Guard",
    "United States", "U.S. Navy", "CENTCOM", "Fifth Fleet",
    "Saudi Arabia", "UAE", "Oman", "Bahrain", "Qatar", "Kuwait",
    "Israel", "IDF",
    "UK", "Royal Navy", "HMS",
    "Houthi", "Ansar Allah",
    "China", "PLAN",
    "Russia",
    "NATO", "EU",
    "OPEC",
    "IMO",
    "Lloyd's",
]


def extract_actors(text: str) -> list[str]:
    """Extract mentioned key actors from text."""
    found: list[str] = []
    text_lower = text.lower()
    for actor in _ACTORS:
        if actor.lower() in text_lower:
            found.append(actor)
    return list(dict.fromkeys(found))  # dedupe preserving order
