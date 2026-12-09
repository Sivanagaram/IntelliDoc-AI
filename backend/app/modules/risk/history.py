"""SQL-backed `intellidoc_ml.contracts.HistoryLookup`.

The risk engine runs in a worker thread (asyncio.to_thread) and calls these *sync* methods; each one
schedules a coroutine on the event loop (fresh session) and blocks the worker thread on the result.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
from collections.abc import Callable, Coroutine
from typing import Any, TypeVar
from uuid import UUID

from sqlalchemy import text

from app.core.db import get_sessionmaker

T = TypeVar("T")


def _in_event_loop() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True

VENDOR_KEYS = ("vendor_name", "vendor", "supplier_name", "seller_name", "issuer_name")
AMOUNT_KEYS = ("invoice_total", "total_amount", "total", "amount_due", "grand_total")
IBAN_KEYS = ("iban", "vendor_iban", "bank_iban", "bank_account", "account_number")


class SqlHistoryLookup:
    def __init__(self, loop: asyncio.AbstractEventLoop, org_id: UUID, document_id: UUID, doc_type: str,
                 timeout: float = 60.0) -> None:
        self.loop = loop
        self.org_id = org_id
        self.document_id = document_id
        self.doc_type = doc_type
        self.timeout = timeout
        self._cache: dict[tuple[Any, ...], Any] = {}
        self.calls: dict[str, int] = {}

    def _run(self, name: str, key: tuple[Any, ...], fn: Callable[[], Coroutine[Any, Any, T]]) -> T:
        self.calls[name] = self.calls.get(name, 0) + 1
        ck = (name, *key)
        if ck in self._cache:
            cached: T = self._cache[ck]
            return cached
        if _in_event_loop():
            raise RuntimeError("SqlHistoryLookup must be called from a worker thread, not the event loop")
        fut: concurrent.futures.Future[T] = asyncio.run_coroutine_threadsafe(fn(), self.loop)
        result = fut.result(timeout=self.timeout)
        self._cache[ck] = result
        return result

    # ------------------------------------------------------------------ protocol
    def field_occurrences(self, key: str, value: Any) -> list[str]:
        async def q() -> list[str]:
            if value is None or str(value).strip() == "":
                return []
            num = None
            try:
                num = float(str(value).replace(",", ""))
            except ValueError:
                pass
            async with get_sessionmaker()() as s:
                rows = (await s.execute(text("""
                    SELECT DISTINCT f.document_id FROM extracted_fields f
                      JOIN documents d ON d.id = f.document_id
                     WHERE f.org_id = :o AND d.org_id = :o AND d.deleted_at IS NULL AND f.field_key = :k
                       AND f.document_id <> :doc
                       AND (lower(btrim(f.value_text)) = lower(btrim(:v))
                            OR (CAST(:n AS numeric) IS NOT NULL AND f.value_number = CAST(:n AS numeric)))
                """), {"o": self.org_id, "k": key, "doc": self.document_id, "v": str(value),
                       "n": num if num is not None and abs(num) < 1e14 else None})).scalars()
                return [str(r) for r in rows]
        return self._run("field_occurrences", (key, str(value)), q)

    def vendor_amount_stats(self, vendor: str) -> dict[str, float] | None:
        async def q() -> dict[str, float] | None:
            if not vendor:
                return None
            async with get_sessionmaker()() as s:
                row = (await s.execute(text("""
                    SELECT avg(a.value_number)::float8 AS mean, coalesce(stddev_samp(a.value_number), 0)::float8 AS std,
                           count(*)::float8 AS n, min(a.value_number)::float8 AS min, max(a.value_number)::float8 AS max
                      FROM extracted_fields v
                      JOIN extracted_fields a ON a.document_id = v.document_id AND a.field_key = ANY(:ak)
                                             AND a.value_number IS NOT NULL
                      JOIN documents d ON d.id = v.document_id
                     WHERE v.org_id = :o AND d.org_id = :o AND d.deleted_at IS NULL AND v.field_key = ANY(:vk)
                       AND lower(btrim(v.value_text)) = lower(btrim(:vendor)) AND v.document_id <> :doc
                """), {"o": self.org_id, "ak": list(AMOUNT_KEYS), "vk": list(VENDOR_KEYS), "vendor": vendor,
                       "doc": self.document_id})).mappings().first()
                if row is None or not row["n"]:
                    return None
                return {k: float(row[k]) for k in ("mean", "std", "n", "min", "max")}
        return self._run("vendor_amount_stats", (vendor,), q)

    def vendor_bank_accounts(self, vendor: str) -> set[str]:
        async def q() -> set[str]:
            if not vendor:
                return set()
            async with get_sessionmaker()() as s:
                rows = (await s.execute(text("""
                    WITH vdocs AS (
                        SELECT v.document_id FROM extracted_fields v JOIN documents d ON d.id = v.document_id
                         WHERE v.org_id = :o AND d.org_id = :o AND d.deleted_at IS NULL AND v.field_key = ANY(:vk)
                           AND lower(btrim(v.value_text)) = lower(btrim(:vendor)) AND v.document_id <> :doc)
                    SELECT upper(replace(f.value_text, ' ', '')) FROM extracted_fields f
                     WHERE f.org_id = :o AND f.document_id IN (SELECT document_id FROM vdocs)
                       AND f.field_key = ANY(:ik) AND f.value_text IS NOT NULL
                    UNION
                    SELECT upper(replace(coalesce(e.normalized, e.text), ' ', '')) FROM extracted_entities e
                     WHERE e.org_id = :o AND e.document_id IN (SELECT document_id FROM vdocs) AND e.label = 'IBAN'
                """), {"o": self.org_id, "vk": list(VENDOR_KEYS), "ik": list(IBAN_KEYS), "vendor": vendor,
                       "doc": self.document_id})).scalars()
                return {r for r in rows if r}
        return self._run("vendor_bank_accounts", (vendor,), q)

    def numeric_history(self, doc_type: str, limit: int = 2000) -> list[dict[str, Any]]:
        """Past anomaly feature rows (persisted by the risk stage from `ml.risk_features(ctx)`) for the
        current assessments of other non-deleted documents of `doc_type` in this org, newest first."""
        async def q() -> list[dict[str, Any]]:
            async with get_sessionmaker()() as s:
                rows = (await s.execute(text("""
                    SELECT a.features
                      FROM risk_assessments a JOIN documents d ON d.id = a.document_id
                     WHERE a.org_id = :o AND d.org_id = :o AND a.is_current AND a.features IS NOT NULL
                       AND d.deleted_at IS NULL AND d.doc_type::text = :dt AND d.id <> :doc
                     ORDER BY a.created_at DESC LIMIT :lim
                """), {"o": self.org_id, "dt": doc_type, "doc": self.document_id, "lim": int(limit)})).scalars()
                return [dict(r) for r in rows if isinstance(r, dict)]
        return self._run("numeric_history", (doc_type, limit), q)

    def near_duplicates(self, threshold: float = 0.97) -> list[tuple[str, float]]:
        async def q() -> list[tuple[str, float]]:
            from app.core.ml import MLNotAvailable
            from app.modules.search import service as search_service

            async with get_sessionmaker()() as s:
                try:
                    pairs = await search_service.similar_documents(s, self.org_id, self.document_id, k=20,
                                                                   doc_type=self.doc_type)
                except MLNotAvailable:
                    return []
            return [(str(d), float(sc)) for d, sc in pairs if sc >= threshold]
        return self._run("near_duplicates", (round(threshold, 4),), q)
