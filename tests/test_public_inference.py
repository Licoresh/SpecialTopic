"""The public app's concurrent encoder must reproduce the shared sequential encoder exactly."""
from pathlib import Path
import sys

import numpy as np
import pytest

from src import quantized_classifier as shared

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "public-web"))
import public_inference  # noqa: E402

# Synthetic phrases only; mixed lengths so several 16-phrase batches differ in padding.
PHRASES = [
    "data analysis", "python", "sql", "communication skills", "customer service representative",
    "machine learning model evaluation", "microsoft excel", "team leadership", "c++", ".net",
    "business intelligence dashboards", "project management", "inventory control", "welding",
    "bachelor degree in information technology", "problem solving", "teamwork",
] * 4 + [f"synthetic skill phrase number {number} for batching" for number in range(40)]


def encoders_available():
    manifest = shared.json.loads((shared.BUNDLE / "manifest.json").read_text())
    return all((shared.Path.home() / ".cache/future_of_work" / (spec["sha256"] + ".onnx")).is_file()
               for spec in manifest["encoders"].values())


needs_encoders = pytest.mark.skipif(not encoders_available(), reason="INT8 encoder files are not cached locally")


@needs_encoders
def test_concurrent_vectors_equal_sequential_vectors():
    assert np.array_equal(shared.encode_phrases(PHRASES), public_inference.encode_phrases(PHRASES))


@needs_encoders
def test_wrapper_predicts_like_the_released_model_and_keeps_its_identity():
    model = shared.load_final_model()
    fast = public_inference.wrap(model)
    assert isinstance(fast, public_inference.PublicClassifier)
    assert list(fast.predict(PHRASES)) == list(model.predict(PHRASES))
    for attribute in ("version", "name", "classes_", "research_model_name_", "release_status"):
        assert np.array_equal(getattr(fast, attribute), getattr(model, attribute))
    assert not hasattr(fast, "predict_proba")


def test_other_classifiers_are_not_wrapped():
    sentinel = object()
    assert public_inference.wrap(sentinel) is sentinel


def test_public_chart_export_cannot_be_counted_as_job_ads():
    from src.public_engine import analyze_upload, read_job_upload

    report = b"section,label,count,job_title,description\nskills,sql,4,,\npsfEvidence,analytics,3,,Analysis"
    with pytest.raises(ValueError, match="exported chart results"):
        read_job_upload(report, "renamed.csv", hosted=True)
    with pytest.raises(ValueError, match="exported chart results"):
        analyze_upload(report, "jobs-results.csv", {"job_description": "description"}, hosted=True)
    jobs = b"section,label,count,job_title\nengineering,technology,2,Analyst"
    assert len(read_job_upload(jobs, "jobs-results.csv", hosted=True)) == 1


def test_upload_page_does_not_start_encoders(monkeypatch):
    from unittest.mock import Mock
    from streamlit.testing.v1 import AppTest

    prepare = Mock()
    monkeypatch.setattr(public_inference, "_encoder", prepare)
    entry = Path(public_inference.__file__).with_name("streamlit_app.py")
    app = AppTest.from_file(entry).run(timeout=30)
    assert not app.exception and not app.error and len(app.get("file_uploader")) == 1
    prepare.assert_not_called()


def test_cpu_budget_without_process_cpu_count(monkeypatch):
    monkeypatch.delattr(public_inference.os, "process_cpu_count", raising=False)
    monkeypatch.setattr(public_inference.os, "cpu_count", lambda: 2)
    assert 1 <= public_inference.cpu_budget() <= 2


def test_cpu_budget_respects_container_quota(monkeypatch):
    monkeypatch.setattr(public_inference.os, "process_cpu_count", lambda: 32, raising=False)
    real = Path.read_text
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: "200000 100000"
                        if self.as_posix() == "/sys/fs/cgroup/cpu.max" else real(self, *a, **k))
    assert public_inference.cpu_budget() == 2


def test_study_predictions_require_exact_batch_and_release(monkeypatch, tmp_path):
    import json
    from src.utils import digest

    model = public_inference.wrap(shared.load_final_model())
    assert len(model._study) == 209
    assert sum(map(len, model._study.values())) == 53428
    assert all(code.isdigit() and max(map(int, code)) < len(model.classes_) for code in model._study.values())
    model._study = {digest(["sql", "python"]): "01"}
    from unittest.mock import Mock
    encode = Mock(side_effect=RuntimeError("encoder called"))
    monkeypatch.setattr(public_inference, "encode_phrases", encode)
    assert list(model.predict(["sql", "python"])) == list(model.classes_[:2])
    encode.assert_not_called()
    with pytest.raises(RuntimeError, match="encoder called"):
        model.predict(["python", "sql"])

    path = tmp_path / "study.json"
    path.write_bytes(b"damaged")
    monkeypatch.setattr(public_inference, "STUDY_CACHE", path)
    read = public_inference._study_batches.__wrapped__
    assert not read()
    raw = json.dumps({"manifest": "changed", "batches": {"key": "01"}}).encode()
    path.write_bytes(raw)
    monkeypatch.setattr(public_inference, "STUDY_SHA256", digest(raw))
    assert not read()
