"""
Collect news and event data related to the Strait of Hormuz.

Data sources:
  1. GDELT API  — free, no key required, global event database
  2. NewsAPI     — requires NEWSAPI_KEY env var
  3. RSS feeds   — Reuters, AP, Lloyd's List (free, no key)

Each collector returns a list[NewsEvent] sorted chronologically.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Optional
from urllib.parse import quote_plus

import requests

logger = logging.getLogger(__name__)

# Search terms used across all collectors
SEARCH_QUERIES = [
    "Strait of Hormuz",
    "Hormuz shipping",
    "Hormuz tanker",
    "Persian Gulf military",
    "Iran tanker seizure",
    "Hormuz naval",
    "Gulf shipping disruption",
]


@dataclass
class NewsEvent:
    timestamp: datetime
    title: str
    summary: str
    source: str
    url: str
    relevance_score: float = 0.0  # 0-1 how relevant to Hormuz shipping


# ── GDELT collector ──────────────────────────────────────────────────────────

GDELT_DOC_API = "https://api.gdeltproject.org/api/v2/doc/doc"


def collect_gdelt(
    start: str,
    end: str,
    max_records: int = 250,
) -> list[NewsEvent]:
    """
    Query the GDELT DOC 2.0 API for Hormuz-related articles.

    Free, no API key. Rate-limited to ~1 request per 5 seconds.
    Docs: https://blog.gdeltproject.org/gdelt-doc-2-0-api-unveiled/

    Args:
        start: ISO date "YYYY-MM-DD"
        end:   ISO date "YYYY-MM-DD"
        max_records: max articles to return
    """
    events: list[NewsEvent] = []

    for query in SEARCH_QUERIES[:3]:  # limit to avoid rate-limiting
        params = {
            "query": query,
            "mode": "artlist",
            "maxrecords": str(min(max_records, 75)),
            "format": "json",
            "startdatetime": start.replace("-", "") + "000000",
            "enddatetime": end.replace("-", "") + "235959",
            "sort": "datedesc",
        }

        try:
            resp = requests.get(GDELT_DOC_API, params=params, timeout=30)
            resp.raise_for_status()
            data = resp.json()
        except Exception:
            logger.warning("GDELT query failed for %r", query)
            continue

        for article in data.get("articles", []):
            try:
                ts = datetime.strptime(
                    article["seendate"], "%Y%m%dT%H%M%SZ"
                ).replace(tzinfo=timezone.utc)
            except (KeyError, ValueError):
                continue

            events.append(NewsEvent(
                timestamp=ts,
                title=article.get("title", ""),
                summary=article.get("title", ""),  # GDELT artlist has no body
                source=article.get("domain", "gdelt"),
                url=article.get("url", ""),
                relevance_score=0.5,  # baseline; enrichment step will refine
            ))

    # Deduplicate by URL
    seen_urls: set[str] = set()
    deduped: list[NewsEvent] = []
    for e in events:
        if e.url not in seen_urls:
            seen_urls.add(e.url)
            deduped.append(e)

    deduped.sort(key=lambda e: e.timestamp)
    logger.info("GDELT: collected %d unique articles", len(deduped))
    return deduped


# ── NewsAPI collector ────────────────────────────────────────────────────────

NEWSAPI_URL = "https://newsapi.org/v2/everything"


def collect_newsapi(
    start: str,
    end: str,
    max_results: int = 100,
) -> list[NewsEvent]:
    """
    Query NewsAPI for Hormuz-related articles.

    Requires env var NEWSAPI_KEY.
    Register free: https://newsapi.org/register
    Note: free tier only covers last 30 days.
    """
    api_key = os.environ.get("NEWSAPI_KEY")
    if not api_key:
        logger.info("NEWSAPI_KEY not set — skipping NewsAPI collector")
        return []

    combined_query = " OR ".join(f'"{q}"' for q in SEARCH_QUERIES[:3])

    params = {
        "q": combined_query,
        "from": start,
        "to": end,
        "language": "en",
        "sortBy": "publishedAt",
        "pageSize": min(max_results, 100),
        "apiKey": api_key,
    }

    try:
        resp = requests.get(NEWSAPI_URL, params=params, timeout=30)
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        logger.exception("NewsAPI request failed")
        return []

    events: list[NewsEvent] = []
    for article in data.get("articles", []):
        pub = article.get("publishedAt")
        if not pub:
            continue
        ts = datetime.fromisoformat(pub.replace("Z", "+00:00"))

        events.append(NewsEvent(
            timestamp=ts,
            title=article.get("title", ""),
            summary=article.get("description", "") or article.get("title", ""),
            source=article.get("source", {}).get("name", "newsapi"),
            url=article.get("url", ""),
            relevance_score=0.6,
        ))

    events.sort(key=lambda e: e.timestamp)
    logger.info("NewsAPI: collected %d articles", len(events))
    return events


# ── RSS feed collector ───────────────────────────────────────────────────────

RSS_FEEDS = {
    "Reuters Energy": "https://www.reutersagency.com/feed/?best-topics=energy&post_type=best",
    "AP Middle East": "https://rsshub.app/apnews/topics/apf-middleeast",
    "Maritime Executive": "https://maritime-executive.com/feed",
    "gCaptain": "https://gcaptain.com/feed/",
}


def collect_rss(
    start: str,
    end: str,
) -> list[NewsEvent]:
    """
    Parse RSS feeds for Hormuz-related articles.

    No API key required. Filters by keyword relevance.
    """
    try:
        import feedparser
    except ImportError:
        logger.warning("feedparser not installed — skipping RSS collector")
        return []

    start_dt = datetime.fromisoformat(start).replace(tzinfo=timezone.utc)
    end_dt = datetime.fromisoformat(end).replace(tzinfo=timezone.utc)

    keywords = {"hormuz", "strait", "tanker", "persian gulf", "iran", "naval",
                "shipping disruption", "oil tanker", "maritime security"}

    events: list[NewsEvent] = []

    for feed_name, feed_url in RSS_FEEDS.items():
        try:
            feed = feedparser.parse(feed_url)
        except Exception:
            logger.warning("Failed to parse RSS feed: %s", feed_name)
            continue

        for entry in feed.entries:
            # Parse publish date
            pub_parsed = entry.get("published_parsed")
            if not pub_parsed:
                continue
            ts = datetime(*pub_parsed[:6], tzinfo=timezone.utc)

            if ts < start_dt or ts > end_dt:
                continue

            title = entry.get("title", "").lower()
            summary = entry.get("summary", "").lower()
            text = f"{title} {summary}"

            # Simple keyword relevance check
            matches = sum(1 for kw in keywords if kw in text)
            if matches == 0:
                continue

            relevance = min(matches / 3.0, 1.0)

            events.append(NewsEvent(
                timestamp=ts,
                title=entry.get("title", ""),
                summary=entry.get("summary", ""),
                source=feed_name,
                url=entry.get("link", ""),
                relevance_score=round(relevance, 2),
            ))

    events.sort(key=lambda e: e.timestamp)
    logger.info("RSS: collected %d relevant articles", len(events))
    return events


# ── Unified collector ────────────────────────────────────────────────────────

def collect_news(start: str, end: str) -> list[NewsEvent]:
    """
    Collect from all available news sources and merge.

    Returns deduplicated, chronologically sorted list.
    """
    all_events: list[NewsEvent] = []

    for collector in (collect_gdelt, collect_newsapi, collect_rss):
        try:
            events = collector(start=start, end=end)
            all_events.extend(events)
        except Exception:
            logger.exception("News collector %s failed", collector.__name__)

    # Deduplicate by URL
    seen: set[str] = set()
    unique: list[NewsEvent] = []
    for e in all_events:
        key = e.url or f"{e.timestamp.isoformat()}|{e.title[:50]}"
        if key not in seen:
            seen.add(key)
            unique.append(e)

    unique.sort(key=lambda e: e.timestamp)
    logger.info("Total news events collected: %d", len(unique))
    return unique
