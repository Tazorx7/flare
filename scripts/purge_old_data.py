#!/usr/bin/env python3
"""Delete call sessions and reports older than the retention window.

Usage:
  uv run --project backend python scripts/purge_old_data.py
  uv run --project backend python scripts/purge_old_data.py --days 30
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.config import settings  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.services import purge_old_data  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=settings.data_retention_days)
    args = parser.parse_args()
    with SessionLocal() as db:
        result = purge_old_data(db, args.days)
    print(
        f"Purged {result['incidents']} incidents and "
        f"{result['call_sessions']} call sessions older than {args.days} days."
    )


if __name__ == "__main__":
    main()
