"""Build the public prediction cache offline from the approved 500-ad CSV.

Run with the CSV path as the sole argument. Review the printed checksum and
replace STUDY_SHA256 in public_inference.py only after verifying output parity.
"""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "public-web")]

from src.column_mapping import suggest_column_mapping
from src.public_engine import analyze_upload, read_job_upload
from src.quantized_classifier import BUNDLE, load_final_model
from src.utils import digest
from public_inference import STUDY_CACHE, PublicClassifier


def write_cache(batches, classes):
    codes = {name: str(index) for index, name in enumerate(classes)}
    if len(codes) > 10:
        raise ValueError("The prediction cache uses one digit per label.")
    cache = {"manifest": digest(json.loads((BUNDLE / "manifest.json").read_bytes())),
             "batches": {key: "".join(codes[label] for label in labels) for key, labels in batches.items()}}
    raw = (json.dumps(cache, sort_keys=True, indent=2) + "\n").encode()
    STUDY_CACHE.write_bytes(raw)
    print(len(batches), "ordered batches. SHA-256:", digest(raw))


def build(path):
    content = path.read_bytes()
    if digest(content) != "5ea151ebb314eb571b7c8f6179d7bddd9c2e32db8b16c57a32711141fb07594b":
        raise ValueError("Only the approved study upload may populate the release cache.")
    mapping = suggest_column_mapping(read_job_upload(content, path.name, hosted=True).columns, "jobs")[0]
    model = PublicClassifier(load_final_model())
    model._study = {}  # Always regenerate from the actual encoders and SVC.
    batches = {}
    predict = model.predict

    def capture(phrases):
        labels = predict(phrases)
        batches[digest(phrases)] = labels
        return labels

    model.predict = capture
    result = analyze_upload(content, path.name, mapping, hosted=True, model=model)
    print("Full result digest:", digest(result))
    write_cache(batches, model.classes_)


if __name__ == "__main__":
    build(Path(sys.argv[1]))
