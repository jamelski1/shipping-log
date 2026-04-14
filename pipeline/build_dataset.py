"""
Main pipeline: collect data from all sources, classify events,
compute derived features, and write to hormuz_shipping_log.jsonl.

Usage:
    python -m pipeline.build_dataset --start 2024-01-01 --end 2024-06-01
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from collectors.news_events import NewsEvent, collect_news
from collectors.oil_prices import OilPricePoint, collect_oil_prices
from models.schema import (
    DEFAULT_LOG_PATH,
    EscalationSignal,
    EventType,
    OilMarket,
    RollingTrend,
    ShipActivity,
    ShippingLogEntry,
    append_entry,
    read_log,
)
from pipeline.classifier import (
    classify_event,
    compute_disruption_index,
    compute_escalation,
    compute_rolling_trend,
    extract_actors,
)

logger = logging.getLogger(__name__)


def _date_range(start: date, end: date) -> list[date]:
    """Generate inclusive date range."""
    dates = []
    current = start
    while current <= end:
        dates.append(current)
        current += timedelta(days=1)
    return dates


def _build_oil_lookup(prices: list[OilPricePoint]) -> dict[date, OilPricePoint]:
    """Index oil prices by date for quick lookup."""
    return {p.date: p for p in prices}


def _group_news_by_date(events: list[NewsEvent]) -> dict[date, list[NewsEvent]]:
    """Group news events by date."""
    by_date: dict[date, list[NewsEvent]] = {}
    for e in events:
        d = e.timestamp.date()
        by_date.setdefault(d, []).append(e)
    return by_date


def _pick_dominant_event(
    events: list[NewsEvent],
) -> tuple[EventType, float, str, str, list[str]]:
    """
    Given a day's news events, classify each, pick the highest-disruption
    event type, and merge narratives.

    Returns (event_type, confidence, narrative, combined_text, sources).
    """
    if not events:
        return EventType.BASELINE, 0.3, "No significant events reported.", "", []

    classified = []
    for e in events:
        etype, conf = classify_event(e.title, e.summary)
        classified.append((etype, conf, e))

    # Rank by event severity (conflict > disruption > ... > baseline)
    severity_order = {
        EventType.CONFLICT_EVENT: 8,
        EventType.TRAFFIC_DISRUPTION: 7,
        EventType.SHIP_TURNAROUNDS: 6,
        EventType.MILITARY_POSTURING: 5,
        EventType.TRAFFIC_SLOWDOWN: 4,
        EventType.POLICY_ACTION: 3,
        EventType.MARKET_REACTION: 2,
        EventType.BASELINE: 1,
    }
    classified.sort(key=lambda x: severity_order.get(x[0], 0), reverse=True)

    best_type, best_conf, best_event = classified[0]

    # Build narrative from top events
    titles = list(dict.fromkeys(e.title for _, _, e in classified[:5]))
    narrative = " | ".join(t for t in titles if t)
    if not narrative:
        narrative = "Events detected but no headline text available."

    combined_text = " ".join(f"{e.title} {e.summary}" for _, _, e in classified)
    sources = [e.url for _, _, e in classified if e.url]

    return best_type, best_conf, narrative, combined_text, sources


def build_dataset(
    start: str,
    end: str,
    output_path: Path = DEFAULT_LOG_PATH,
) -> list[ShippingLogEntry]:
    """
    Main pipeline entry point.

    1. Collect oil prices from available sources
    2. Collect news events from GDELT / NewsAPI / RSS
    3. For each day in the range:
       a. Classify the day's events
       b. Merge with oil price data
       c. Compute derived features
       d. Write to JSONL

    Returns the list of entries created.
    """
    logger.info("Building dataset: %s to %s", start, end)

    # Step 1: Collect data
    logger.info("Collecting oil prices...")
    oil_prices = collect_oil_prices(start=start, end=end)
    oil_lookup = _build_oil_lookup(oil_prices)

    logger.info("Collecting news events...")
    news_events = collect_news(start=start, end=end)
    news_by_date = _group_news_by_date(news_events)

    # Step 2: Build entries day by day
    start_date = date.fromisoformat(start)
    end_date = date.fromisoformat(end)
    dates = _date_range(start_date, end_date)

    entries: list[ShippingLogEntry] = []
    prev_disruption: Optional[int] = None

    # Load existing entries to get last disruption for trend continuity
    existing = read_log(output_path)
    if existing:
        prev_disruption = existing[-1].disruption_index

    for d in dates:
        day_news = news_by_date.get(d, [])
        day_oil = oil_lookup.get(d)

        # Classify the day's events
        event_type, confidence, narrative, combined_text, sources = (
            _pick_dominant_event(day_news)
        )

        # Extract actors
        actors = extract_actors(combined_text)

        # Compute escalation
        escalation = compute_escalation(event_type, combined_text)

        # Oil market data
        oil_change = None
        if day_oil:
            oil_change = day_oil.brent_change_pct or day_oil.wti_change_pct

        oil_market = OilMarket(
            brent=day_oil.brent if day_oil else None,
            wti=day_oil.wti if day_oil else None,
            price_change_pct=oil_change,
        )

        # Disruption index
        disruption = compute_disruption_index(event_type, escalation, oil_change)

        # Rolling trend
        trend = compute_rolling_trend(disruption, prev_disruption)

        # Timestamp at noon UTC for daily resolution
        timestamp = datetime(d.year, d.month, d.day, 12, 0, 0, tzinfo=timezone.utc)

        entry = ShippingLogEntry(
            timestamp_utc=timestamp,
            time_window=f"{d.isoformat()}T00:00Z -> {d.isoformat()}T23:59Z",
            event_type=event_type,
            location="Strait of Hormuz",
            ship_activity=ShipActivity(),  # populated by AIS data if available
            oil_market=oil_market,
            narrative_summary=narrative[:500],  # cap length
            key_actors=actors,
            disruption_index=disruption,
            escalation_signal=escalation,
            rolling_trend=trend,
            confidence=round(confidence, 2),
            sources=sources[:10],  # cap source list
        )

        append_entry(entry, output_path)
        entries.append(entry)
        prev_disruption = disruption

    logger.info("Created %d entries in %s", len(entries), output_path)
    return entries


def generate_summary(entries: list[ShippingLogEntry]) -> dict:
    """
    Generate the summary section: key inflection points, peak disruption,
    first escalation, and market reaction lag.
    """
    if not entries:
        return {"error": "No entries to summarize"}

    # Peak disruption
    peak = max(entries, key=lambda e: e.disruption_index)

    # First escalation signal above LOW
    first_escalation = None
    for e in entries:
        if e.escalation_signal != EscalationSignal.LOW:
            first_escalation = e
            break

    # Key inflection points (disruption jumps > 20 points)
    inflection_points = []
    for i in range(1, len(entries)):
        delta = entries[i].disruption_index - entries[i - 1].disruption_index
        if abs(delta) > 20:
            inflection_points.append({
                "timestamp": entries[i].timestamp_utc.isoformat(),
                "disruption_delta": delta,
                "event_type": entries[i].event_type.value,
                "narrative": entries[i].narrative_summary[:200],
            })

    # Market reaction lag: time between first HIGH escalation and next oil spike
    market_lag = None
    first_high = None
    for e in entries:
        if e.escalation_signal == EscalationSignal.HIGH and first_high is None:
            first_high = e
        if (first_high and e.oil_market.price_change_pct is not None
                and abs(e.oil_market.price_change_pct) > 2):
            lag = e.timestamp_utc - first_high.timestamp_utc
            market_lag = {
                "escalation_timestamp": first_high.timestamp_utc.isoformat(),
                "market_reaction_timestamp": e.timestamp_utc.isoformat(),
                "lag_hours": lag.total_seconds() / 3600,
            }
            break

    return {
        "total_entries": len(entries),
        "date_range": {
            "start": entries[0].timestamp_utc.isoformat(),
            "end": entries[-1].timestamp_utc.isoformat(),
        },
        "peak_disruption": {
            "timestamp": peak.timestamp_utc.isoformat(),
            "disruption_index": peak.disruption_index,
            "event_type": peak.event_type.value,
        },
        "first_escalation": {
            "timestamp": first_escalation.timestamp_utc.isoformat(),
            "signal": first_escalation.escalation_signal.value,
            "event_type": first_escalation.event_type.value,
        } if first_escalation else None,
        "inflection_points": inflection_points[:5],
        "market_reaction_lag": market_lag,
    }
