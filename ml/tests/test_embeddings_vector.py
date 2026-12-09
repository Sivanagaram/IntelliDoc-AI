from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from intellidoc_ml.contracts import DocumentText
from intellidoc_ml.embeddings.chunker import chunk_document, count_tokens
from intellidoc_ml.vector.faiss_store import FaissStore


def test_chunker_respects_pages_and_limits(svc: Any, docs: dict[str, DocumentText]) -> None:
    for name, doc in docs.items():
        chunks = svc.chunk(doc)
        assert chunks, name
        assert [c.index for c in chunks] == list(range(len(chunks)))
        page_texts = {p.page_number: p.text for p in doc.pages}
        for c in chunks:
            assert c.token_count <= 256 + 8
            assert c.page_number in page_texts
            for line in c.text.split("\n"):
                assert line in page_texts[c.page_number]  # never crosses pages
            assert c.bbox is not None


def test_chunker_overlap_on_long_text(docs: dict[str, DocumentText]) -> None:
    chunks = chunk_document(docs["04_contract_auto_renewal.pdf"], max_tokens=60, overlap_tokens=15)
    assert len(chunks) > 3
    shared = sum(
        1
        for a, b in zip(chunks, chunks[1:], strict=False)
        if a.page_number == b.page_number and set(a.text.split("\n")) & set(b.text.split("\n"))
    )
    assert shared >= 1
    assert count_tokens("Hello, world!") == 4


def test_encoder(svc: Any) -> None:
    v = svc.embed(
        ["The invoice total is due on Friday.", "Payment is due at the end of the week.", "Bananas are yellow."]
    )
    assert v.shape == (3, svc.embedding_dim) and v.dtype == np.float32
    assert np.allclose(np.linalg.norm(v, axis=1), 1.0, atol=1e-4)
    assert float(v[0] @ v[1]) > float(v[0] @ v[2])
    assert svc.embedding_model == "sentence-transformers/all-MiniLM-L6-v2" and svc.embedding_dim == 384


def _rand(n: int, d: int = 8, seed: int = 0) -> np.ndarray:
    x = np.random.default_rng(seed).normal(size=(n, d)).astype(np.float32)
    return x / np.linalg.norm(x, axis=1, keepdims=True)


def test_faiss_add_search_remove_persist(tmp_path: Path) -> None:
    store = FaissStore(tmp_path, dim=8)
    vecs = _rand(20)
    store.add("org_a", list(range(100, 120)), vecs)
    assert store.path("org_a").exists() and not list(tmp_path.glob("*.tmp*"))
    hits = store.search("org_a", vecs[3], k=3)
    assert hits[0][0] == 103 and hits[0][1] == pytest.approx(1.0, abs=1e-5)
    allowed = {110, 111}
    hits = store.search("org_a", vecs[3], k=5, allow_ids=allowed)
    assert {h[0] for h in hits} == allowed
    store.remove("org_a", [103])
    assert 103 not in {h[0] for h in store.search("org_a", vecs[3], k=5)}
    store.add("org_a", [104], vecs[:1])  # upsert replaces
    assert store.count("org_a") == 19
    fresh = FaissStore(tmp_path, dim=8)  # reload from disk
    assert fresh.count("org_a") == 19
    assert fresh.search("org_b", vecs[0], k=3) == []  # orgs are isolated
    assert fresh.search("org_a", vecs[0], k=3, allow_ids=set()) == []


def test_faiss_validation(tmp_path: Path) -> None:
    store = FaissStore(tmp_path, dim=8)
    with pytest.raises(ValueError):
        store.path("../evil")
    with pytest.raises(ValueError):
        store.add("o", [1, 2], _rand(1))
    with pytest.raises(ValueError):
        store.add("o", [1], _rand(1, d=4))


def test_faiss_concurrent_writers(tmp_path: Path) -> None:
    store = FaissStore(tmp_path, dim=8)
    errors: list[BaseException] = []

    def worker(i: int) -> None:
        try:
            store.add("org", list(range(i * 10, i * 10 + 10)), _rand(10, seed=i))
        except BaseException as e:  # pragma: no cover
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors and FaissStore(tmp_path, dim=8).count("org") == 60


def test_service_index_roundtrip(svc: Any, docs: dict[str, DocumentText], tmp_path: Path, monkeypatch: Any) -> None:
    store = FaissStore(tmp_path, dim=svc.embedding_dim)
    monkeypatch.setattr(svc, "_store", store)
    chunks = svc.chunk(docs["04_contract_auto_renewal.pdf"])
    vecs = svc.embed([c.text for c in chunks])
    ids = list(range(1, len(chunks) + 1))
    svc.index_add("test-org", ids, vecs)
    q = svc.embed_query("Which law governs the agreement?")
    top = svc.index_search("test-org", q, k=2)
    assert any("governed by the laws" in chunks[i - 1].text for i, _ in top)
    svc.index_remove("test-org", ids)
    assert svc.index_search("test-org", q, k=2) == []


def _clustered(n: int, d: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    centers = rng.normal(size=(40, d))
    x = centers[rng.integers(0, 40, n)] + 0.35 * rng.normal(size=(n, d))
    x = x.astype(np.float32)
    return x / np.linalg.norm(x, axis=1, keepdims=True)


def test_faiss_ivf_auto_migration(tmp_path: Path) -> None:
    d = 32
    store = FaissStore(tmp_path, dim=d, ivf_threshold=1500)
    vecs = _clustered(2000, d, seed=1)
    ids = np.arange(10_000, 12_000)
    store.add("big", ids[:1000], vecs[:1000])
    assert store.kind("big") == "flat"
    store.add("big", ids[1000:], vecs[1000:])  # crosses the threshold -> IVF
    assert store.kind("big") == "ivf" and store.count("big") == 2000
    assert not list(tmp_path.glob("*.tmp*"))
    queries = _clustered(100, d, seed=2)
    exact = np.argsort(-(queries @ vecs.T), axis=1)[:, :10]
    recalls = []
    for q, ex in zip(queries, exact, strict=True):
        got = {h[0] for h in store.search("big", q, k=10)}
        recalls.append(len(got & {int(ids[i]) for i in ex}) / 10)
    assert float(np.mean(recalls)) >= 0.95, np.mean(recalls)
    # ids preserved, remove/upsert/allow_ids still work, and a fresh process view loads the IVF index
    assert store.search("big", vecs[5], k=1)[0][0] == 10_005
    store.remove("big", [10_005])
    assert 10_005 not in {h[0] for h in store.search("big", vecs[5], k=5)}
    allowed = {10_100, 11_900}
    assert {h[0] for h in store.search("big", vecs[100], k=5, allow_ids=allowed)} == allowed
    fresh = FaissStore(tmp_path, dim=d, ivf_threshold=1500)
    assert fresh.kind("big") == "ivf" and fresh.count("big") == 1999
