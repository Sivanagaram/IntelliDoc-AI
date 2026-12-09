"""Stop the embedded dev PostgreSQL (data/pg) cleanly (`pg_ctl stop -m fast`)."""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
sys.path.insert(0, str(BACKEND))


def main() -> int:
    from app.core.pgdev import stop_embedded_pg

    data = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "data" / "pg"
    return 0 if stop_embedded_pg(data) else 1


if __name__ == "__main__":
    raise SystemExit(main())
