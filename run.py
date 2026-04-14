#!/usr/bin/env python3
"""
CLI entry point for the Strait of Hormuz shipping-log data pipeline.

Usage:
    # One-time historical reconstruction
    python run.py collect --start 2024-01-01 --end 2024-06-01

    # Continuous monitoring (runs every N minutes)
    python run.py monitor --interval 60

    # Generate summary from existing data
    python run.py summary

    # Validate the JSONL log file
    python run.py validate
"""

from __future__ import annotations

import json
import logging
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import click

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent))

from models.schema import DEFAULT_LOG_PATH, read_log
from pipeline.build_dataset import build_dataset, generate_summary

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("shipping-log")


@click.group()
def cli():
    """Strait of Hormuz shipping-log data pipeline."""
    pass


@cli.command()
@click.option("--start", required=True, help="Start date (YYYY-MM-DD)")
@click.option("--end", required=True, help="End date (YYYY-MM-DD)")
@click.option("--output", default=str(DEFAULT_LOG_PATH), help="Output JSONL path")
def collect(start: str, end: str, output: str):
    """Collect historical data and build the JSONL dataset."""
    output_path = Path(output)
    click.echo(f"Collecting data from {start} to {end}...")
    click.echo(f"Output: {output_path.resolve()}")

    entries = build_dataset(start=start, end=end, output_path=output_path)

    click.echo(f"\nDone. Created {len(entries)} entries.")

    # Print summary
    if entries:
        summary = generate_summary(entries)
        click.echo("\n--- Dataset Summary ---")
        click.echo(json.dumps(summary, indent=2))


@cli.command()
@click.option("--interval", default=60, help="Minutes between runs (default: 60)")
@click.option("--lookback-hours", default=6, help="Hours of data per run (default: 6)")
@click.option("--output", default=str(DEFAULT_LOG_PATH), help="Output JSONL path")
def monitor(interval: int, lookback_hours: int, output: str):
    """Continuously monitor and append new observations."""
    output_path = Path(output)
    click.echo(f"Monitoring mode: running every {interval} minutes")
    click.echo(f"Lookback window: {lookback_hours} hours")
    click.echo(f"Output: {output_path.resolve()}")
    click.echo("Press Ctrl+C to stop.\n")

    while True:
        now = datetime.now(timezone.utc)
        start = (now - timedelta(hours=lookback_hours)).strftime("%Y-%m-%d")
        end = now.strftime("%Y-%m-%d")

        try:
            entries = build_dataset(start=start, end=end, output_path=output_path)
            click.echo(
                f"[{now.isoformat()}] Appended {len(entries)} entries."
            )
        except Exception:
            logger.exception("Collection run failed")

        click.echo(f"Sleeping {interval} minutes...\n")
        time.sleep(interval * 60)


@cli.command()
@click.option("--output", default=str(DEFAULT_LOG_PATH), help="JSONL path to summarize")
def summary(output: str):
    """Generate a summary from the existing dataset."""
    path = Path(output)
    if not path.exists():
        click.echo(f"No log file found at {path}. Run 'collect' first.")
        sys.exit(1)

    entries = read_log(path)
    if not entries:
        click.echo("Log file is empty.")
        sys.exit(1)

    click.echo(f"Loaded {len(entries)} entries from {path}")
    result = generate_summary(entries)
    click.echo(json.dumps(result, indent=2))


@cli.command()
@click.option("--output", default=str(DEFAULT_LOG_PATH), help="JSONL path to validate")
def validate(output: str):
    """Validate all entries in the JSONL log file."""
    path = Path(output)
    if not path.exists():
        click.echo(f"No log file found at {path}")
        sys.exit(1)

    errors = 0
    total = 0

    with open(path) as fh:
        for i, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            total += 1
            try:
                from models.schema import ShippingLogEntry
                ShippingLogEntry.model_validate_json(line)
            except Exception as e:
                errors += 1
                click.echo(f"Line {i}: INVALID — {e}")

    if errors == 0:
        click.echo(f"All {total} entries are valid.")
    else:
        click.echo(f"\n{errors}/{total} entries have validation errors.")
        sys.exit(1)


if __name__ == "__main__":
    cli()
