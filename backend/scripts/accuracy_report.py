"""Accuracy report for the image forgery ensemble.

Runs every image of two folders (real / fake) through the full detector stack
and prints a per-image table plus aggregate metrics (accuracy, AUC, false
positives on real photos, misses on fakes).

Usage (from backend/):

    python scripts/accuracy_report.py --real /path/real --fake /path/fake
    python scripts/accuracy_report.py --real R --fake F --strip-metadata

``--strip-metadata`` re-saves every sample as a plain JPEG/PNG with no EXIF,
XMP or C2PA manifest, so the numbers reflect the hardest real-world case:
provenance removed before analysis.
"""
from __future__ import annotations

import argparse
import io
import os
import sys
import tempfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from PIL import Image  # noqa: E402

from app.services import detector as det  # noqa: E402

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def _list(folder: str) -> list[str]:
    out = []
    for name in sorted(os.listdir(folder)):
        if os.path.splitext(name)[1].lower() in IMAGE_EXTS:
            out.append(os.path.join(folder, name))
    return out


def _strip_metadata(path: str, out_dir: str) -> str:
    """Re-save the pixels only: no EXIF, no XMP, no C2PA chunk."""
    img = Image.open(path).convert("RGB")
    base = os.path.splitext(os.path.basename(path))[0]
    target = os.path.join(out_dir, base + ".jpg")
    img.save(target, format="JPEG", quality=95)
    return target


def _auc(pos: list[float], neg: list[float]) -> float:
    """Rank-based AUC (Mann-Whitney U). 1.0 = perfect separation."""
    if not pos or not neg:
        return float("nan")
    wins = 0.0
    for p in pos:
        for n in neg:
            wins += 1.0 if p > n else 0.5 if p == n else 0.0
    return wins / (len(pos) * len(neg))


def run(real_dir: str, fake_dir: str, strip: bool, json_out: str | None = None) -> int:
    tmp_dir = tempfile.mkdtemp(prefix="dg-eval-") if strip else None
    rows = []

    def one(path: str, truth: str) -> None:
        src = _strip_metadata(path, tmp_dir) if strip else path
        with open(src, "rb") as fh:
            raw = fh.read()
        img = Image.open(io.BytesIO(raw))
        img.load()
        _real, fake, _conf, _axes = det.analyze_image_forgery(img, raw_bytes=raw)
        tier = det.last_quality().get("tier", "good")
        verdict = det.classify_verdict_calibrated(fake, tier)
        rows.append(
            {
                "name": os.path.basename(path),
                "truth": truth,
                "fake": round(float(fake), 4),
                "tier": tier,
                "verdict": verdict,
                "votes": dict(det.last_votes()),
            }
        )

    for path in _list(real_dir):
        one(path, "real")
    for path in _list(fake_dir):
        one(path, "fake")

    print(f"{'image':34s} {'truth':5s} {'fused':>7s} {'tier':9s} {'verdict':10s} votes")
    for r in rows:
        votes = " ".join(f"{k}={v:.3f}" for k, v in r["votes"].items())
        print(
            f"{r['name'][:34]:34s} {r['truth']:5s} {r['fake']:7.4f} "
            f"{r['tier']:9s} {r['verdict']:10s} {votes}"
        )

    fake_probs = [r["fake"] for r in rows if r["truth"] == "fake"]
    real_probs = [r["fake"] for r in rows if r["truth"] == "real"]

    # Accuracy at the shipped verdict rule: fake => condemned, real => cleared.
    # "uncertain" counts as a miss for both sides (honest review band).
    correct = sum(
        1 for r in rows
        if (r["truth"] == "fake" and r["verdict"] == "fake")
        or (r["truth"] == "real" and r["verdict"] == "real")
    )
    uncertain = sum(1 for r in rows if r["verdict"] == "uncertain")
    fp = sum(1 for r in rows if r["truth"] == "real" and r["verdict"] == "fake")
    fn = sum(1 for r in rows if r["truth"] == "fake" and r["verdict"] == "real")

    print()
    print(f"samples            : {len(rows)} ({len(real_probs)} real / {len(fake_probs)} fake)")
    print(f"metadata           : {'stripped' if strip else 'as provided'}")
    print(f"accuracy           : {correct}/{len(rows)} = {correct / len(rows):.1%}")
    print(f"uncertain (review) : {uncertain}")
    print(f"false positives    : {fp} (real called fake)")
    print(f"false negatives    : {fn} (fake called real)")
    print(f"AUC                : {_auc(fake_probs, real_probs):.3f}")
    if tmp_dir:
        print(f"stripped copies    : {tmp_dir}")
    if json_out:
        # Raw votes per image: the training input for scripts/train_decider.py
        with open(json_out, "w", encoding="utf-8") as fh:
            import json as _json

            _json.dump(rows, fh, indent=1)
        print(f"rows written       : {json_out}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--real", required=True, help="folder of authentic images")
    ap.add_argument("--fake", required=True, help="folder of AI-generated / edited images")
    ap.add_argument("--strip-metadata", action="store_true", help="remove EXIF/XMP/C2PA first")
    ap.add_argument("--json-out", default=None, help="write per-image rows (votes, tier) as JSON")
    args = ap.parse_args()
    return run(args.real, args.fake, args.strip_metadata, args.json_out)


if __name__ == "__main__":
    raise SystemExit(main())
