"""Standalone CLI to backfill geo_locations cache for activities and food discounts."""
import argparse
import asyncio
import json
from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db.session import SessionLocal, engine  # noqa: E402
from app.services.geocoding import backfill_geo_locations  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Backfill persistent Taiwan geocode cache.")
    parser.add_argument(
        "--layers",
        default="activities,food_discounts",
        help="Comma-separated layers: activities,food_discounts",
    )
    parser.add_argument("--limit", type=int, default=100, help="Max Google Geocoding API calls")
    parser.add_argument("--dry-run", action="store_true", help="Compute stats without DB/API writes")
    parser.add_argument(
        "--force-retry-errors",
        action="store_true",
        help="Retry cached rows whose previous status was not ok",
    )
    return parser.parse_args()


async def _run(args: argparse.Namespace) -> int:
    selected = tuple(
        part.strip()
        for part in args.layers.split(",")
        if part.strip() in ("activities", "food_discounts")
    )
    if not selected:
        raise ValueError("No valid layers specified")
    try:
        async with SessionLocal() as db:
            stats = await backfill_geo_locations(
                db,
                layers=selected,
                limit=max(1, min(args.limit, 1000)),
                dry_run=args.dry_run,
                force_retry_errors=args.force_retry_errors,
            )
        print(json.dumps(stats, ensure_ascii=False))
        return 0
    finally:
        await engine.dispose()


def main() -> int:
    return asyncio.run(_run(parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
