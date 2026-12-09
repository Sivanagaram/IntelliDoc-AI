"""Per-org FAISS store: IndexIDMap2(IndexFlatIP) at <ML_DATA_DIR>/faiss/<org_id>.index.

Writes hold a cross-process file lock and save atomically (write *.tmp, then os.replace). Readers keep an
in-memory copy and reload it when the file's mtime changes, so several processes can share the index.
"""

from __future__ import annotations

import logging
import os
import re
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np

from intellidoc_ml.config import get_settings

log = logging.getLogger(__name__)
_ORG_RE = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


class FaissStore:
    """Per-org index. Starts as exact ``IndexIDMap2(IndexFlatIP)`` and auto-migrates to
    ``IndexIDMap2(IndexIVFFlat)`` (nlist ≈ 4·√N, capped at N/39 so every list has enough training points;
    nprobe 16) once N exceeds ``ivf_threshold`` (env ``ML_FAISS_IVF_THRESHOLD``, default 200000). The migration
    keeps the ids, runs under the per-org write lock + file lock and is saved atomically, so concurrent searches
    see either the old flat index or the complete IVF index, never a partial one.
    """

    def __init__(self, root: Path | None = None, dim: int = 384, ivf_threshold: int | None = None,
                 nprobe: int | None = None) -> None:  # fmt: skip
        self.root = root or get_settings().faiss_dir
        self.dim = dim
        self.ivf_threshold = ivf_threshold if ivf_threshold is not None else _env_int("ML_FAISS_IVF_THRESHOLD", 200_000)
        self.nprobe = nprobe if nprobe is not None else _env_int("ML_FAISS_NPROBE", 16)
        self._cache: dict[str, tuple[float, Any]] = {}
        self._locks: dict[str, threading.RLock] = {}
        self._guard = threading.Lock()

    # ------------------------------------------------------------------ paths & locks
    def path(self, org_id: str) -> Path:
        if not _ORG_RE.match(org_id) or org_id in {".", ".."}:
            raise ValueError(f"invalid org_id for index file: {org_id!r}")
        return self.root / f"{org_id}.index"

    def _lock(self, org_id: str) -> threading.RLock:
        with self._guard:
            return self._locks.setdefault(org_id, threading.RLock())

    def _file_lock(self, org_id: str) -> Any:
        from filelock import FileLock

        self.root.mkdir(parents=True, exist_ok=True)
        return FileLock(str(self.path(org_id)) + ".lock", timeout=60)

    # ------------------------------------------------------------------ load/save
    def _new(self) -> Any:
        import faiss

        return faiss.IndexIDMap2(faiss.IndexFlatIP(self.dim))

    def _load(self, org_id: str) -> Any:
        import faiss

        p = self.path(org_id)
        if not p.exists():
            return self._new()
        mtime = p.stat().st_mtime
        cached = self._cache.get(org_id)
        if cached is not None and cached[0] == mtime:
            return cached[1]
        index = faiss.read_index(str(p))
        if index.d != self.dim:
            raise ValueError(f"index {p} has dim {index.d}, expected {self.dim}: reindex required")
        self._configure(index)
        self._cache[org_id] = (mtime, index)
        return index

    # ------------------------------------------------------------------ IVF migration
    @staticmethod
    def _inner(index: Any) -> Any:
        import faiss

        return faiss.downcast_index(index.index) if hasattr(index, "index") else index

    def kind(self, org_id: str) -> str:
        """'flat' or 'ivf' (for diagnostics/tests)."""
        import faiss

        with self._lock(org_id):
            return "ivf" if isinstance(self._inner(self._load(org_id)), faiss.IndexIVF) else "flat"

    def _configure(self, index: Any) -> None:
        import faiss

        inner = self._inner(index)
        if isinstance(inner, faiss.IndexIVF):
            inner.nprobe = min(self.nprobe, inner.nlist)

    def _migrate_to_ivf(self, index: Any) -> Any:
        import math

        import faiss

        n = int(index.ntotal)
        ids = faiss.vector_to_array(index.id_map).astype(np.int64)
        vecs = self._inner(index).reconstruct_n(0, n)
        nlist = max(1, min(int(4 * math.sqrt(n)), n // 39))
        quantizer = faiss.IndexFlatIP(self.dim)
        ivf = faiss.IndexIVFFlat(quantizer, self.dim, nlist, faiss.METRIC_INNER_PRODUCT)
        rng = np.random.default_rng(0)
        sample = vecs if n <= 256 * nlist else vecs[rng.choice(n, 256 * nlist, replace=False)]
        ivf.train(np.ascontiguousarray(sample, dtype=np.float32))
        ivf.nprobe = min(self.nprobe, nlist)
        new = faiss.IndexIDMap2(ivf)
        new.add_with_ids(np.ascontiguousarray(vecs, dtype=np.float32), ids)
        new.referenced_objects = [ivf, quantizer]  # type: ignore[attr-defined]  # keep SWIG wrappers alive
        log.info("migrated FAISS index to IVF: N=%d nlist=%d nprobe=%d", n, nlist, ivf.nprobe)
        return new

    def _save(self, org_id: str, index: Any) -> None:
        import faiss

        p = self.path(org_id)
        tmp = p.with_suffix(f".index.tmp{os.getpid()}")
        faiss.write_index(index, str(tmp))
        os.replace(tmp, p)
        self._cache[org_id] = (p.stat().st_mtime, index)

    # ------------------------------------------------------------------ API
    def add(self, org_id: str, ids: Sequence[int], vectors: Any) -> None:
        vecs = np.ascontiguousarray(np.asarray(vectors, dtype=np.float32))
        id_arr = np.asarray(list(ids), dtype=np.int64)
        if vecs.ndim != 2 or vecs.shape[1] != self.dim:
            raise ValueError(f"vectors must have shape (n, {self.dim}), got {vecs.shape}")
        if len(id_arr) != vecs.shape[0]:
            raise ValueError("ids and vectors length mismatch")
        if len(id_arr) == 0:
            return
        if len(set(id_arr.tolist())) != len(id_arr):
            raise ValueError("duplicate ids in one add() call")
        with self._lock(org_id), self._file_lock(org_id):
            import faiss

            index = self._load(org_id)
            index.remove_ids(faiss.IDSelectorBatch(id_arr))  # upsert semantics
            index.add_with_ids(vecs, id_arr)
            inner = self._inner(index)
            if isinstance(inner, faiss.IndexFlat) and index.ntotal > self.ivf_threshold:
                index = self._migrate_to_ivf(index)  # built aside; swapped in by the atomic save below
            self._save(org_id, index)

    def remove(self, org_id: str, ids: Sequence[int]) -> None:
        id_arr = np.asarray(list(ids), dtype=np.int64)
        if len(id_arr) == 0 or not self.path(org_id).exists():
            return
        with self._lock(org_id), self._file_lock(org_id):
            import faiss

            index = self._load(org_id)
            index.remove_ids(faiss.IDSelectorBatch(id_arr))
            self._save(org_id, index)

    def count(self, org_id: str) -> int:
        with self._lock(org_id):
            return int(self._load(org_id).ntotal)

    @staticmethod
    def _filtered_ivf(index: Any, inner: Any, q: np.ndarray, k: int, allow_ids: set[int]) -> list[tuple[int, float]]:
        """Exact top-k restricted to ``allow_ids``: probe every list but only score selected ids."""
        import faiss

        sel = faiss.IDSelectorBatch(np.asarray(sorted(allow_ids), dtype=np.int64))
        params = faiss.SearchParametersIVF(sel=sel, nprobe=int(inner.nlist))  # type: ignore[call-arg]  # stub gap
        scores, ids = index.search(q, min(k, len(allow_ids)), params=params)
        return [(int(i), float(sc)) for i, sc in zip(ids[0], scores[0], strict=True) if i != -1]

    def search(self, org_id: str, query: Any, k: int, allow_ids: set[int] | None = None) -> list[tuple[int, float]]:
        q = np.ascontiguousarray(np.asarray(query, dtype=np.float32).reshape(1, -1))
        if q.shape[1] != self.dim:
            raise ValueError(f"query must have dim {self.dim}")
        if k <= 0 or (allow_ids is not None and not allow_ids):
            return []
        with self._lock(org_id):
            index = self._load(org_id)
            n = int(index.ntotal)
            if n == 0:
                return []
            import faiss

            inner = self._inner(index)
            if allow_ids is not None and isinstance(inner, faiss.IndexIVF):
                # IVF + filter: allowed vectors may sit in unprobed lists, so search exactly within the allowed set.
                return self._filtered_ivf(index, inner, q, k, allow_ids)
            fetch = min(n, k if allow_ids is None else max(k * 5, k + 50))
            while True:
                scores, ids = index.search(q, fetch)
                hits = [(int(i), float(s)) for i, s in zip(ids[0], scores[0], strict=True) if i != -1]
                if allow_ids is not None:
                    hits = [h for h in hits if h[0] in allow_ids]
                if len(hits) >= k or fetch >= n:
                    return hits[:k]
                fetch = min(n, fetch * 4)
