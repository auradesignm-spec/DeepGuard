"""Bench the vendored is-it-ai ONNX detector on a real/fake folder pair.

    python scripts/bench_modern.py --real <dir> --fake <dir>

Prints the raw logit, the mapped probability and the peak-trace flag for each
image, then AUC and accuracy at the arbiter's decision band.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.services import modern_detector  # noqa: E402

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def list_images(d):
    return sorted(
        os.path.join(d, f) for f in os.listdir(d) if os.path.splitext(f)[1].lower() in IMAGE_EXTS
    )


def auc(y, s):
    pos = [v for t, v in zip(y, s) if t == 1]
    neg = [v for t, v in zip(y, s) if t == 0]
    if not pos or not neg:
        return float("nan")
    wins = sum(1.0 if p > n else 0.5 if p == n else 0.0 for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--real", required=True)
    ap.add_argument("--fake", required=True)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "..", "..", "cand_out", "is_it_ai.json"))
    args = ap.parse_args()

    model = modern_detector.load_modern_detector()
    if model is None:
        raise SystemExit("modern detector unavailable")

    files = [(p, 0) for p in list_images(args.real)] + [(p, 1) for p in list_images(args.fake)]
    rows, y, s = [], [], []
    for path, truth in files:
        got = modern_detector.modern_prob(model, path)
        if got is None:
            print("ERROR", path, flush=True)
            continue
        prob, logit = got
        rows.append({"file": os.path.basename(path), "truth": truth, "fake_prob": round(prob, 4), "logit": round(logit, 3)})
        y.append(truth)
        s.append(prob)
        print(f"  {'FAKE' if truth else 'real'}  p={prob:.3f}  logit={logit:+.2f}  {os.path.basename(path)}", flush=True)

    print(f"\nAUC={auc(y, s):.3f}  n={len(rows)}")
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump({"model": "is-it-ai", "auc": auc(y, s), "rows": rows}, f, indent=1)


if __name__ == "__main__":
    main()
