"""Manual retention purge: hard-delete soft-deleted documents older than each org's retention_days.

Usage (from backend/, with DATABASE_URL set or the embedded dev Postgres running):
  .venv/Scripts/python scripts/purge.py            # purge
  .venv/Scripts/python scripts/purge.py --dry-run  # list candidates only
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
sys.path.insert(0, str(BACKEND))


async def run(dry_run: bool) -> dict[str, object]:
    from app.core import models_all  # noqa: F401
    from app.core.db import dispose_engine
    from app.modules.documents.retention import purge_expired

    try:
        return await purge_expired(dry_run=dry_run)
    finally:
        await dispose_engine()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    from app.core.config import load_env_file_into_environ

    load_env_file_into_environ()
    if not os.environ.get("DATABASE_URL"):
        from app.core.pgdev import read_postmaster_pid, with_database

        info = read_postmaster_pid(REPO / "data" / "pg")
        if info is None or not info.port:
            print("DATABASE_URL not set and the embedded dev Postgres (data/pg) is not running", file=sys.stderr)
            return 2
        os.environ["DATABASE_URL"] = with_database(f"postgresql://postgres:@{info.host}:{info.port}/postgres",
                                                   "intellidoc")
    print(json.dumps(asyncio.run(run(args.dry_run)), indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
