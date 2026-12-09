from __future__ import annotations

import subprocess
import sys
from typing import Any

from intellidoc_ml.contracts import MLService


def test_facade_satisfies_protocol(svc: Any) -> None:
    assert isinstance(svc, MLService)
    from intellidoc_ml.service import get_ml_service

    assert get_ml_service() is svc


def test_package_import_is_light() -> None:
    code = (
        "import sys, intellidoc_ml, intellidoc_ml.contracts, intellidoc_ml.service; "
        "heavy = {'torch','paddle','spacy','sklearn','faiss','sentence_transformers','cv2'} & set(sys.modules); "
        "print(sorted(heavy))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert out.stdout.strip() == "[]", out.stdout + out.stderr


def test_model_inventory(svc: Any) -> None:
    inv = svc.model_inventory()
    names = {m["name"] for m in inv}
    assert {"doc-classifier", "anomaly-iforest", "clause-risk"} <= names
    for m in inv:
        assert {"name", "task", "version", "framework", "metrics", "artifact_uri"} <= set(m)
    clf = next(m for m in inv if m["name"] == "doc-classifier")
    assert clf["metrics"]["macro_f1"] > 0.9 and clf["artifact_uri"].startswith("file:")


def test_model_inventory_tasks_match_db_enum(svc: Any) -> None:
    import re
    from pathlib import Path

    from intellidoc_ml.service import MODEL_TASKS

    schema = (Path(__file__).resolve().parents[2] / "docs" / "architecture" / "03-database-schema.md").read_text(
        encoding="utf-8"
    )
    m = re.search(r"CREATE TYPE model_task\s+AS ENUM \(([^)]*)\)", schema)
    assert m is not None
    db_tasks = set(re.findall(r"'([a-z_]+)'", m.group(1))) | {"ocr"}  # 'ocr' added by a backend migration
    assert set(MODEL_TASKS) == db_tasks
    inv = svc.model_inventory()
    by_task = {mm["task"] for mm in inv}
    assert by_task <= db_tasks
    assert {"classifier", "anomaly", "text_risk", "embedding", "ner", "ocr"} <= by_task
    ner = next(mm for mm in inv if mm["task"] == "ner")
    emb = next(mm for mm in inv if mm["task"] == "embedding")
    assert ner["name"] == "en_core_web_sm" and ner["metrics"]["installed"] is True
    assert emb["name"] == "sentence-transformers/all-MiniLM-L6-v2" and emb["metrics"]["dim"] == 384


def test_spacy_model_declared_in_nlp_extra() -> None:
    import tomllib
    from pathlib import Path

    py = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
    nlp = py["project"]["optional-dependencies"]["nlp"]
    assert any(d.startswith("en_core_web_sm @ https://") and d.endswith(".whl") for d in nlp)


def test_missing_spacy_model_is_actionable_and_degrades(monkeypatch: Any) -> None:
    import spacy

    from intellidoc_ml.contracts import DocumentText, OCRBlock, OCRLine, PageOCR
    from intellidoc_ml.nlp import spacy_pipeline as sp

    def boom(*a: Any, **k: Any) -> Any:
        raise OSError("[E050] Can't find model 'en_core_web_sm'")

    line = OCRLine("Email jane@x.example IBAN GB82 WEST 1234 5698 7654 32 Jane Smith", (0.1, 0.1, 0.9, 0.12), 1.0)
    doc = DocumentText((PageOCR(1, line.text, (OCRBlock("text", line.bbox, (line,)),), 1.0, "native"),))
    sp.reset_nlp_cache()
    monkeypatch.setattr(spacy, "load", boom)
    try:
        import pytest

        with pytest.raises(sp.SpacyModelMissingError, match="uv pip install"):
            sp.get_nlp()
        ents = sp.extract_entities(doc)  # degrades to rule-only entities
        assert {e.label for e in ents} >= {"EMAIL", "IBAN"} and all(e.source == "rule" for e in ents)
        monkeypatch.setenv("ML_SPACY_REQUIRED", "1")
        with pytest.raises(sp.SpacyModelMissingError):
            sp.extract_entities(doc)
    finally:
        monkeypatch.undo()
        sp.reset_nlp_cache()
    assert sp.spacy_available()
