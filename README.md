# shipping-log

Data collection pipeline for maritime activity in the Strait of Hormuz. Collects, normalizes, and stores structured observations from real data sources for use in predictive modeling (disruption forecasting, oil price regression, escalation classification).

## Data Sources

| Source | Type | API Key Required | Coverage |
|--------|------|-----------------|----------|
| **yfinance** | Oil prices (Brent, WTI) | No | Full history |
| **EIA API** | Oil prices (official U.S. data) | Yes (free) | Full history |
| **FRED API** | Oil prices (Federal Reserve) | Yes (free) | Full history |
| **GDELT** | News/event database | No | 2015–present |
| **NewsAPI** | News articles | Yes (free tier: 30 days) | Varies |
| **RSS feeds** | Reuters, AP, Maritime Executive | No | Recent only |

## Setup

```bash
pip install -r requirements.txt
```

### Optional API Keys

```bash
export EIA_API_KEY="your-key"       # https://www.eia.gov/opendata/register.php
export NEWSAPI_KEY="your-key"       # https://newsapi.org/register
export FRED_API_KEY="your-key"      # https://fred.stlouisfed.org/docs/api/api_key.html
```

The pipeline works without any API keys (uses yfinance + GDELT + RSS), but additional keys improve coverage and redundancy.

## Usage

### Historical Reconstruction

```bash
python run.py collect --start 2024-01-01 --end 2024-06-01
```

### Continuous Monitoring

```bash
python run.py monitor --interval 60 --lookback-hours 6
```

### Validate Dataset

```bash
python run.py validate
```

### Generate Summary

```bash
python run.py summary
```

## Output Format

Data is written to `hormuz_shipping_log.jsonl` — one JSON object per line:

```json
{
  "timestamp_utc": "2024-04-15T12:00:00Z",
  "time_window": "2024-04-15T00:00Z -> 2024-04-15T23:59Z",
  "event_type": "military_posturing",
  "location": "Strait of Hormuz",
  "ship_activity": {
    "estimated_total": null,
    "tankers_transiting": null,
    "tankers_waiting": null,
    "turnarounds": null
  },
  "oil_market": {
    "brent": 89.50,
    "wti": 84.20,
    "price_change_pct": 1.3
  },
  "narrative_summary": "U.S. Navy deploys additional carrier group...",
  "key_actors": ["United States", "U.S. Navy", "Iran"],
  "disruption_index": 45,
  "escalation_signal": "medium",
  "rolling_trend": "increasing",
  "confidence": 0.7,
  "sources": ["https://..."]
}
```

### Event Types

| Type | Description |
|------|-------------|
| `baseline` | Normal operations |
| `traffic_slowdown` | Reduced throughput |
| `traffic_disruption` | Significant disruption |
| `ship_turnarounds` | Vessels rerouting |
| `military_posturing` | Naval deployments / exercises |
| `conflict_event` | Active hostilities |
| `policy_action` | Sanctions, statements, diplomacy |
| `market_reaction` | Oil price / insurance shifts |

### Derived Features

- **disruption_index** (0–100): Composite severity score
- **escalation_signal** (low/medium/high): Conflict risk level
- **rolling_trend**: Direction vs. previous entry

## Project Structure

```
shipping-log/
├── run.py                      # CLI entry point
├── config.py                   # Configuration
├── requirements.txt
├── models/
│   └── schema.py               # Pydantic models, JSONL I/O
├── collectors/
│   ├── oil_prices.py           # yfinance / EIA / FRED
│   └── news_events.py          # GDELT / NewsAPI / RSS
├── pipeline/
│   ├── classifier.py           # Event classification & derived features
│   └── build_dataset.py        # Main orchestrator
└── hormuz_shipping_log.jsonl   # Output dataset (append-only)
```

## Extending

- **AIS Data**: Add a collector in `collectors/` for MarineTraffic or VesselFinder API to populate `ship_activity` fields
- **NLP Classifier**: Replace keyword matching in `pipeline/classifier.py` with a fine-tuned transformer
- **Sentiment**: Add a sentiment model to compute `sentiment_score` from narrative text
- **Scheduling**: Use cron, Airflow, or systemd timers instead of the built-in monitor loop
