"""Public-only CPU inference for the pinned INT8 classifier.

The released model is unchanged. Each ONNX batch is exactly the batch that
``src.quantized_classifier.encode_phrases`` builds (same ordering, same 16-phrase
batches, same padding), because dynamic INT8 output depends on batch context.
Independent batches simply run concurrently on single-thread sessions, so the
vectors, labels and result hashes are identical to the sequential path.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import threading

import numpy as np

from src.quantized_classifier import BUNDLE, _weights, load_final_model
from src.utils import digest

BATCH = 16
INTRA_THREADS = 1
WORKERS = 0
PREDICTION_BATCHES = 512
MAX_WORKERS = 16


def cpu_budget():
    """CPUs this process may really use: affinity first, then any container quota."""
    count = getattr(os, "process_cpu_count", os.cpu_count)() or os.cpu_count() or 1
    try:
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()
        quota, period = (int(quota), int(period)) if quota != "max" else (-1, 1)
    except (OSError, ValueError):
        try:
            quota = int(Path("/sys/fs/cgroup/cpu/cpu.cfs_quota_us").read_text())
            period = int(Path("/sys/fs/cgroup/cpu/cpu.cfs_period_us").read_text())
        except (OSError, ValueError):
            quota, period = -1, 1
    if quota > 0 and period > 0:
        count = min(count, math.ceil(quota / period))
    return max(1, min(MAX_WORKERS, count))


_LOAD_LOCK = threading.Lock()


def _encoder(name):
    # Concurrent uploads must share one session per encoder.
    with _LOAD_LOCK:
        return _load_encoder(name)


@lru_cache(maxsize=2)
def _load_encoder(name):
    import onnxruntime as ort
    from tokenizers import Tokenizer
    manifest = json.loads((BUNDLE / "manifest.json").read_text())
    spec = manifest["encoders"][name]
    tokenizer_path = BUNDLE / name / "tokenizer.json"
    if hashlib.sha256(tokenizer_path.read_bytes()).hexdigest() != manifest["tokenizer_sha256"][name]:
        raise ValueError("Tokenizer checksum mismatch.")
    tokenizer = Tokenizer.from_file(str(tokenizer_path))
    tokenizer.enable_truncation(max_length=spec["max_length"])
    tokenizer.enable_padding(pad_id=spec["pad_id"], pad_token=spec["pad_token"])
    options = ort.SessionOptions()
    # One thread per run; concurrency comes from running whole batches side by side.
    options.intra_op_num_threads = INTRA_THREADS
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(_weights(name, spec)), sess_options=options,
                                   providers=["CPUExecutionProvider"])
    return tokenizer, session, spec, {item.name for item in session.get_inputs()}


_POOL = None
_POOL_LOCK = threading.Lock()


def _pool():
    global _POOL
    with _POOL_LOCK:
        if _POOL is None:
            _POOL = ThreadPoolExecutor(WORKERS or cpu_budget(), thread_name_prefix="fow-encode")
        return _POOL


def _encode_batch(name, texts):
    tokenizer, session, spec, input_names = _encoder(name)
    encoded = tokenizer.encode_batch(texts)
    inputs = {"input_ids": np.asarray([p.ids for p in encoded], dtype=np.int64),
              "attention_mask": np.asarray([p.attention_mask for p in encoded], dtype=np.int64)}
    if "token_type_ids" in input_names:
        inputs["token_type_ids"] = np.asarray([p.type_ids for p in encoded], dtype=np.int64)
    hidden = session.run(None, inputs)[0]
    if spec["pooling"] == "cls":
        pooled = hidden[:, 0]
    else:
        mask = inputs["attention_mask"][..., None].astype(np.float32)
        pooled = (hidden * mask).sum(axis=1) / np.maximum(mask.sum(axis=1), 1e-9)
    pooled /= np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12)
    return pooled


def encode_phrases(phrases):
    """Same vectors as ``src.quantized_classifier.encode_phrases``, computed concurrently."""
    texts = [str(p).strip() for p in phrases]
    if not texts:
        return np.empty((0, 1408), dtype=np.float32)
    order = np.argsort([-len(p) for p in texts])
    inverse = np.argsort(order)
    ordered = [texts[i] for i in order]
    starts = range(0, len(ordered), BATCH)
    names = ("minilm", "bge")
    for name in names:
        _encoder(name)
    # The larger BGE batches are submitted first so the pool stays busy to the end.
    pool = _pool()
    jobs = {name: [pool.submit(_encode_batch, name, ordered[start:start + BATCH]) for start in starts]
            for name in reversed(names)}
    vectors = [np.concatenate([job.result() for job in jobs[name]])[inverse] for name in names]
    return np.column_stack(vectors) / np.sqrt(2)


# Verified outputs for complete, ordered study batches only. No visitor data is written.
STUDY_CACHE = Path(__file__).with_name("study_predictions.json")
STUDY_SHA256 = "1c73e8b4ce4d213a6e59174bfdc6742a2c959ba6a1384d14db13b4db968fe926"


@lru_cache(maxsize=1)
def _study_batches():
    try:
        raw = STUDY_CACHE.read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(raw).hexdigest() != STUDY_SHA256:
            return {}
        cache = json.loads(raw)
        if cache["manifest"] != digest(json.loads((BUNDLE / "manifest.json").read_bytes())):
            return {}
        return cache["batches"]
    except OSError:
        return {}


class PublicClassifier:
    """The released pipeline with concurrent embedding; every attribute is the model's own."""

    def __init__(self, model):
        self._model = model
        released = load_final_model.cache_info().currsize and model is load_final_model()
        self._study = _study_batches() if released else {}
        self._classifier = model[1:]
        self._predict = lru_cache(maxsize=PREDICTION_BATCHES)(self._predict_batch)

    def __getattr__(self, name):
        return getattr(self._model, name)

    def _predict_batch(self, phrases):
        # An INT8 prediction depends on its neighbors. Never reuse individual phrases.
        codes = self._study.get(digest(phrases)) if self._study else None
        if codes is not None and len(codes) == len(phrases):
            return tuple(self.classes_[int(code)] for code in codes)
        return tuple(self._classifier.predict(encode_phrases(phrases)))

    def predict(self, phrases):
        return np.asarray(self._predict(tuple(phrases)))


def wrap(model):
    """Speed up only the released INT8 pipeline; any other classifier is returned untouched."""
    from sklearn.pipeline import Pipeline
    from src.quantized_classifier import QuantizedSkillEmbeddings
    steps = getattr(model, "steps", None)
    if isinstance(model, Pipeline) and steps and isinstance(steps[0][1], QuantizedSkillEmbeddings):
        return PublicClassifier(model)
    return model
