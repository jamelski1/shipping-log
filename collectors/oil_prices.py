"""
Collect historical Brent & WTI crude oil prices.

Data sources (in priority order):
  1. yfinance  — free, no API key, covers Brent (BZ=F) and WTI (CL=F)
  2. EIA API   — requires EIA_API_KEY env var
  3. FRED API  — requires FRED_API_KEY env var (series DCOILBRENTEU, DCOILWTICO)

Each collector returns a list[OilPricePoint] sorted chronologically.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Optional

import requests

logger = logging.getLogger(__name__)


@dataclass
class OilPricePoint:
    date: date
    brent: Optional[float] = None
    wti: Optional[float] = None
    brent_change_pct: Optional[float] = None
    wti_change_pct: Optional[float] = None
    source: str = ""


# ── yfinance collector ───────────────────────────────────────────────────────

def collect_yfinance(
    start: str,
    end: str,
    interval: str = "1d",
) -> list[OilPricePoint]:
    """
    Fetch Brent (BZ=F) and WTI (CL=F) futures from Yahoo Finance.

    Args:
        start: ISO date string, e.g. "2024-01-01"
        end:   ISO date string, e.g. "2024-06-01"
        interval: "1h", "1d", "1wk" etc.
    """
    try:
        import yfinance as yf
    except ImportError:
        logger.warning("yfinance not installed — skipping Yahoo Finance collector")
        return []

    brent_ticker = yf.Ticker("BZ=F")
    wti_ticker = yf.Ticker("CL=F")

    brent_hist = brent_ticker.history(start=start, end=end, interval=interval)
    wti_hist = wti_ticker.history(start=start, end=end, interval=interval)

    # Merge on date index
    all_dates = sorted(set(brent_hist.index.date) | set(wti_hist.index.date))

    brent_by_date = {d: row["Close"] for d, row in zip(brent_hist.index.date, brent_hist.itertuples())}
    wti_by_date = {d: row["Close"] for d, row in zip(wti_hist.index.date, wti_hist.itertuples())}

    points: list[OilPricePoint] = []
    prev_brent: Optional[float] = None
    prev_wti: Optional[float] = None

    for d in all_dates:
        brent_val = brent_by_date.get(d)
        wti_val = wti_by_date.get(d)

        brent_pct = None
        if brent_val is not None and prev_brent is not None and prev_brent != 0:
            brent_pct = round((brent_val - prev_brent) / prev_brent * 100, 2)

        wti_pct = None
        if wti_val is not None and prev_wti is not None and prev_wti != 0:
            wti_pct = round((wti_val - prev_wti) / prev_wti * 100, 2)

        points.append(OilPricePoint(
            date=d,
            brent=round(brent_val, 2) if brent_val is not None else None,
            wti=round(wti_val, 2) if wti_val is not None else None,
            brent_change_pct=brent_pct,
            wti_change_pct=wti_pct,
            source="yfinance",
        ))

        if brent_val is not None:
            prev_brent = brent_val
        if wti_val is not None:
            prev_wti = wti_val

    logger.info("yfinance: collected %d oil price points", len(points))
    return points


# ── EIA API collector ────────────────────────────────────────────────────────

EIA_BRENT_SERIES = "PET.RBRTE.D"
EIA_WTI_SERIES = "PET.RWTC.D"


def collect_eia(
    start: str,
    end: str,
) -> list[OilPricePoint]:
    """
    Fetch daily Brent & WTI from the U.S. Energy Information Administration API v2.

    Requires env var EIA_API_KEY.
    Register free: https://www.eia.gov/opendata/register.php
    """
    api_key = os.environ.get("EIA_API_KEY")
    if not api_key:
        logger.info("EIA_API_KEY not set — skipping EIA collector")
        return []

    def _fetch_series(series_id: str) -> dict[date, float]:
        url = "https://api.eia.gov/v2/petroleum/pri/spt/data/"
        params = {
            "api_key": api_key,
            "frequency": "daily",
            "data[0]": "value",
            "facets[series][]": series_id,
            "start": start,
            "end": end,
            "sort[0][column]": "period",
            "sort[0][direction]": "asc",
        }
        resp = requests.get(url, params=params, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        result: dict[date, float] = {}
        for row in data.get("response", {}).get("data", []):
            d = date.fromisoformat(row["period"])
            val = row.get("value")
            if val is not None:
                result[d] = float(val)
        return result

    brent_data = _fetch_series(EIA_BRENT_SERIES)
    wti_data = _fetch_series(EIA_WTI_SERIES)

    all_dates = sorted(set(brent_data) | set(wti_data))
    points: list[OilPricePoint] = []
    prev_brent: Optional[float] = None
    prev_wti: Optional[float] = None

    for d in all_dates:
        b = brent_data.get(d)
        w = wti_data.get(d)

        brent_pct = None
        if b is not None and prev_brent is not None and prev_brent != 0:
            brent_pct = round((b - prev_brent) / prev_brent * 100, 2)

        wti_pct = None
        if w is not None and prev_wti is not None and prev_wti != 0:
            wti_pct = round((w - prev_wti) / prev_wti * 100, 2)

        points.append(OilPricePoint(
            date=d,
            brent=round(b, 2) if b is not None else None,
            wti=round(w, 2) if w is not None else None,
            brent_change_pct=brent_pct,
            wti_change_pct=wti_pct,
            source="eia",
        ))

        if b is not None:
            prev_brent = b
        if w is not None:
            prev_wti = w

    logger.info("EIA: collected %d oil price points", len(points))
    return points


# ── FRED API collector ───────────────────────────────────────────────────────

FRED_BRENT_SERIES = "DCOILBRENTEU"
FRED_WTI_SERIES = "DCOILWTICO"


def collect_fred(
    start: str,
    end: str,
) -> list[OilPricePoint]:
    """
    Fetch daily Brent & WTI from the FRED (Federal Reserve) API.

    Requires env var FRED_API_KEY.
    Register free: https://fred.stlouisfed.org/docs/api/api_key.html
    """
    api_key = os.environ.get("FRED_API_KEY")
    if not api_key:
        logger.info("FRED_API_KEY not set — skipping FRED collector")
        return []

    def _fetch_series(series_id: str) -> dict[date, float]:
        url = "https://api.stlouisfed.org/fred/series/observations"
        params = {
            "series_id": series_id,
            "api_key": api_key,
            "file_type": "json",
            "observation_start": start,
            "observation_end": end,
        }
        resp = requests.get(url, params=params, timeout=30)
        resp.raise_for_status()
        result: dict[date, float] = {}
        for obs in resp.json().get("observations", []):
            if obs["value"] != ".":
                result[date.fromisoformat(obs["date"])] = float(obs["value"])
        return result

    brent_data = _fetch_series(FRED_BRENT_SERIES)
    wti_data = _fetch_series(FRED_WTI_SERIES)

    all_dates = sorted(set(brent_data) | set(wti_data))
    points: list[OilPricePoint] = []
    prev_brent: Optional[float] = None
    prev_wti: Optional[float] = None

    for d in all_dates:
        b = brent_data.get(d)
        w = wti_data.get(d)

        brent_pct = None
        if b is not None and prev_brent is not None and prev_brent != 0:
            brent_pct = round((b - prev_brent) / prev_brent * 100, 2)

        wti_pct = None
        if w is not None and prev_wti is not None and prev_wti != 0:
            wti_pct = round((w - prev_wti) / prev_wti * 100, 2)

        points.append(OilPricePoint(
            date=d,
            brent=round(b, 2) if b is not None else None,
            wti=round(w, 2) if w is not None else None,
            brent_change_pct=brent_pct,
            wti_change_pct=wti_pct,
            source="fred",
        ))

        if b is not None:
            prev_brent = b
        if w is not None:
            prev_wti = w

    logger.info("FRED: collected %d oil price points", len(points))
    return points


# ── Unified collector ────────────────────────────────────────────────────────

def collect_oil_prices(start: str, end: str) -> list[OilPricePoint]:
    """
    Try all sources in priority order, return the first that succeeds.

    Priority: yfinance > EIA > FRED
    """
    for collector in (collect_yfinance, collect_eia, collect_fred):
        try:
            points = collector(start=start, end=end)
            if points:
                return points
        except Exception:
            logger.exception("Collector %s failed", collector.__name__)
    logger.warning("All oil price collectors returned empty results")
    return []
