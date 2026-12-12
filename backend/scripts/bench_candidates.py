"""Benchmark candidate HF detector models on a labelled image folder pair.

Usage:
    python scripts/bench_candidates.py --real <dir> --fake <dir> --models a,b,c

Writes one JSON per model to <out>/<slug>.json with per-image fake_probs, and
prints accuracy/AUC so we can decide which candidates deserve an arbiter vote.
Nothing here touches production code or config.
"""

import argparse
import json
import os
import sys

import numpy as np

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
FAKE_LABELS = ["ai", "deepfake", "artificial", "fake", "generated", "synthesized", "spoof", "manipulated", "artificial_image"]
REAL_LABELS = ["realism", "real", "human", "hum", "natural", "original", "bonafide", "authentic", "photo", "nature"]


def list_images(d):
    return sorted(
        os.path.join(d, f) for f in os.listdir(d) if os.path.splitext(f)[1].lower() in IMAGE_EXTS
    )


def fake_prob_from_predictions(preds):
    fake = real = 0.0
    for p in preds:
        label = str(p.get("label", "")).lower()
        score = float(p.get("score", 0.0))
        if any(k in label for k in FAKE_LABELS):
            fake += score
        elif any(k in label for k in REAL_LABELS):
            real += score
    total = fake + real
    if total <= 0:
        # Binary heads often abbreviate a label ("hum"). If exactly one class
        # matched, the other class is whatever is left.
        if len(preds) == 2 and fake > 0:
            return None
        return None
    return fake / total


def auc(y_true, scores):
    pos = [s for y, s in zip(y_true, scores) if y == 1]
    neg = [s for y, s in zip(y_true, scores) if y == 0]
    if not pos or not neg:
        return float("nan")
    wins = sum(1.0 if p > n else 0.5 if p == n else 0.0 for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--real", required=True)
    ap.add_argument("--fake", required=True)
    ap.add_argument("--models", required=True)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "..", "..", "cand_out"))
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    files = [(p, 0) for p in list_images(args.real)] + [(p, 1) for p in list_images(args.fake)]

    from transformers import pipeline  # noqa: E402

    for model_id in [m.strip() for m in args.models.split(",") if m.strip()]:
        print(f"\n=== {model_id} ===", flush=True)
        try:
            clf = pipeline("image-classification", model=model_id)
        except Exception as e:
            print(f"LOAD FAILED: {e}", flush=True)
            continue
        print("labels:", list(clf.model.config.id2label.values()), flush=True)

        rows, y, s = [], [], []
        for path, truth in files:
            try:
                probs = clf(path, top_k=None)
                fp = fake_prob_from_predictions(probs)
            except Exception as e:
                print(f"  {os.path.basename(path)}: ERROR {e}", flush=True)
                continue
            if fp is None:
                print(f"  {os.path.basename(path)}: no label match {[p['label'] for p in probs]}", flush=True)
                continue
            rows.append({"file": os.path.basename(path), "truth": truth, "fake_prob": round(fp, 4)})
            y.append(truth)
            s.append(fp)
        a = auc(y, s)
        # accuracy at 0.5 with an "uncertain" band of 0.35-0.65
        correct = sum(
            1 for r in rows
            if (r["fake_prob"] >= 0.65 and r["truth"] == 1) or (r["fake_prob"] <= 0.35 and r["truth"] == 0)
        )
        print(f"AUC={a:.3f}  acc@{0.65}/{0.35}={correct}/{len(rows)}", flush=True)
        for r in rows:
            print(f"  {'FAKE' if r['truth'] else 'real'}  {r['fake_prob']:.3f}  {r['file']}", flush=True)
        slug = model_id.replace("/", "__")
        with open(os.path.join(args.out, slug + ".json"), "w", encoding="utf-8") as f:
            json.dump({"model": model_id, "auc": a, "rows": rows}, f, indent=1)


if __name__ == "__main__":
    sys.exit(main())
